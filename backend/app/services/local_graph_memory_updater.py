"""Write simulation activity through the private Graphiti service."""

from datetime import datetime, timezone
from queue import Empty, Full, Queue
from threading import Event, Lock, Thread
from uuid import UUID, uuid4, uuid5

from .graph.client import GraphServiceError, ProjectGraphClient
from .graph_activity import AgentActivity


class LocalGraphMemoryIncomplete(RuntimeError):
    """The local graph may contain only a prefix of the simulation activity."""

    def __init__(self, reason: str):
        super().__init__(
            f"Simulation graph memory is incomplete ({reason}). "
            "Reset or delete the project graph after writes finish, then run the simulation again."
        )


class LocalGraphMemoryUpdater:
    """One producer and one bounded worker per simulation run."""

    QUEUE_SIZE = 256
    ATTEMPTS = 3
    DRAIN_TIMEOUT = 120
    MAX_TEXT_BYTES = 32 * 1024

    def __init__(self, client: ProjectGraphClient, simulation_id: str):
        self.graph_id = client.graph_id
        self._client = client
        self._simulation_id = simulation_id
        self._run_id = uuid4()
        self._queue = Queue(maxsize=self.QUEUE_SIZE)
        self._enqueue_lock = Lock()
        self._closed = Event()
        self._aborted = Event()
        self._worker_thread = Thread(target=self._write_activities, daemon=True)
        self._worker_error: str | None = None
        self._producer_error: str | None = None
        self._committed = 0

    @property
    def _running(self):
        return not self._closed.is_set()

    def start(self):
        self._worker_thread.start()

    def mark_log_failure(self):
        self._producer_error = "invalid or unreadable activity log"

    def add_activity_from_dict(self, data: dict, platform: str, *, position: int):
        if data.get("success") is False or data.get("action_type") == "DO_NOTHING":
            return
        if self._worker_error or self._producer_error:
            return
        try:
            action_type = data["action_type"]
            if not isinstance(action_type, str) or not action_type.strip():
                raise ValueError
            # Existing OASIS loggers emit local wall time. Convert it in the
            # backend's own timezone, shared with the simulation subprocess.
            timestamp = datetime.fromisoformat(data["timestamp"]).astimezone(timezone.utc)
            activity = AgentActivity(
                platform=platform,
                agent_id=data["agent_id"],
                agent_name=data["agent_name"],
                action_type=action_type,
                action_args=data.get("action_args") or {},
                round_num=data["round"],
                timestamp=timestamp.isoformat(),
            )
            text = activity.to_episode_text()
            if not 0 < len(text.encode("utf-8")) <= self.MAX_TEXT_BYTES:
                raise ValueError
        except (AttributeError, KeyError, OSError, OverflowError, TypeError, ValueError):
            self._producer_error = "invalid activity log entry"
            return

        with self._enqueue_lock:
            if self._closed.is_set():
                return
            try:
                self._queue.put({
                    "activity_id": uuid5(self._run_id, f"{platform}:{position}").hex,
                    "platform": platform,
                    "simulation_id": self._simulation_id,
                    "run_id": self._run_id.hex,
                    "text": text,
                    "reference_time": timestamp.isoformat(),
                }, timeout=2)
            except Full:
                self._producer_error = "activity queue capacity exceeded"

    def _append(self, activity: dict) -> None:
        for attempt in range(self.ATTEMPTS):
            try:
                result = self._client.ingest("append_activity", activity)
                try:
                    UUID(result["episode_uuid"])
                except (AttributeError, KeyError, TypeError, ValueError):
                    raise GraphServiceError("Invalid activity acknowledgement", code="invalid_response")
                return
            except GraphServiceError as error:
                retryable = error.status is None or error.status in {408, 429} or error.status >= 500
                if not retryable or attempt == self.ATTEMPTS - 1 or self._aborted.is_set():
                    raise
                if self._aborted.wait(timeout=0.25 * (2 ** attempt)):
                    raise

    def _write_activities(self):
        while not self._aborted.is_set():
            if self._closed.is_set() and self._queue.empty():
                return
            try:
                activity = self._queue.get(timeout=0.1)
            except Empty:
                continue
            try:
                self._append(activity)
            except GraphServiceError as error:
                self._worker_error = error.code or "activity write failed"
                return
            except Exception:
                self._worker_error = "activity write failed"
                return
            self._committed += 1

    def stop(self):
        # The runner stops reading the action logs before calling stop.
        with self._enqueue_lock:
            self._closed.set()
        self._worker_thread.join(timeout=self.DRAIN_TIMEOUT)
        if self._worker_thread.is_alive():
            self._worker_error = "activity drain timed out"
            self._aborted.set()
            raise LocalGraphMemoryIncomplete(self._worker_error)
        if error := self._producer_error or self._worker_error:
            raise LocalGraphMemoryIncomplete(error)

    def get_stats(self) -> dict:
        return {
            "graph_id": self.graph_id,
            "queued": self._queue.qsize(),
            "committed": self._committed,
            "running": self._running,
        }
