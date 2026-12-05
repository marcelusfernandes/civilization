"""Write simulation activity through the private Graphiti service."""

from datetime import datetime, timezone
from hashlib import sha256
import json
from queue import Empty, Full, Queue
from threading import Condition, Event, Lock, Thread
from uuid import UUID, uuid4, uuid5

from .graph.client import GraphServiceError, ProjectGraphClient
from .graph_activity import AgentActivity


class LocalGraphMemoryIncomplete(RuntimeError):
    """The local graph may contain only a prefix of the simulation activity."""

    def __init__(self, reason: str):
        super().__init__(
            f"Simulation graph memory is incomplete ({reason}). "
            "Resume graph synchronization if the simulation rounds finished. Keep the original action logs."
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
        self.run_id = uuid4().hex
        self._queue = Queue(maxsize=self.QUEUE_SIZE)
        self._enqueue_lock = Lock()
        self._closed = Event()
        self._aborted = Event()
        self._worker_thread = Thread(target=self._write_activities, daemon=True)
        self._worker_error: str | None = None
        self._producer_error: str | None = None
        self._committed = 0
        self._total = 0
        self._progress = Condition()
        self._finished = False
        self._log_hashes = {}

    @property
    def _running(self):
        return not self._closed.is_set()

    def start(self):
        self._worker_thread.start()

    def mark_log_failure(self):
        self._producer_error = "invalid or unreadable activity log"

    @staticmethod
    def eligible(data: dict) -> bool:
        return data.get("success") is not False and data.get("action_type") != "DO_NOTHING"

    def track_action(self, data: dict, platform: str, position: int):
        # Fingerprint even the tail that could not enter a full or failed queue.
        # Separate streams make this independent of platform polling order.
        digest = self._log_hashes.setdefault(platform, sha256())
        digest.update(json.dumps([position, data], sort_keys=True, separators=(",", ":")).encode())

    @property
    def log_digests(self):
        return {platform: h.hexdigest() for platform, h in self._log_hashes.items()}

    def make_activity(self, data: dict, platform: str, position: int) -> dict:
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
        except (AttributeError, KeyError, OSError, OverflowError, TypeError, ValueError):
            raise LocalGraphMemoryIncomplete("invalid activity log entry") from None
        return {
            "activity_id": uuid5(UUID(self.run_id), f"{platform}:{position}").hex,
            "platform": platform,
            "simulation_id": self._simulation_id,
            "run_id": self.run_id,
            "text": text,
            "reference_time": timestamp.isoformat(),
        }

    def validate_activity_text(self, activity: dict):
        try:
            if 0 < len(activity["text"].encode("utf-8")) <= self.MAX_TEXT_BYTES:
                return
        except UnicodeEncodeError:
            pass
        raise LocalGraphMemoryIncomplete("invalid activity log entry")

    def add_activity_from_dict(self, data: dict, platform: str, *, position: int):
        if not self.eligible(data):
            return
        self.track_action(data, platform, position)
        self._total += 1
        if self._worker_error or self._producer_error:
            return
        try:
            activity = self.make_activity(data, platform, position)
            self.validate_activity_text(activity)
        except LocalGraphMemoryIncomplete:
            self._producer_error = "invalid activity log entry"
            return

        with self._enqueue_lock:
            if self._closed.is_set():
                return
            try:
                self._queue.put(activity, timeout=2)
            except Full:
                self._producer_error = "activity queue capacity exceeded"

    def append(self, activity: dict) -> str:
        for attempt in range(self.ATTEMPTS):
            try:
                result = self._client.ingest("append_activity", activity)
                try:
                    episode = UUID(result["episode_uuid"])
                except (AttributeError, KeyError, TypeError, ValueError):
                    raise GraphServiceError("Invalid activity acknowledgement", code="invalid_response")
                return str(episode)
            except GraphServiceError as error:
                retryable = error.status is None or error.status in {408, 429} or error.status >= 500
                if not retryable or attempt == self.ATTEMPTS - 1 or self._aborted.is_set():
                    raise
                if self._aborted.wait(timeout=0.25 * (2 ** attempt)):
                    raise

    def _write_activities(self):
        try:
            self._consume()
        finally:
            with self._progress:
                self._finished = True
                self._progress.notify_all()

    def _consume(self):
        while not self._aborted.is_set():
            if self._closed.is_set() and self._queue.empty():
                return
            try:
                activity = self._queue.get(timeout=0.1)
            except Empty:
                continue
            try:
                self.append(activity)
            except GraphServiceError as error:
                self._worker_error = error.code or "activity write failed"
                return
            except Exception:
                self._worker_error = "activity write failed"
                return
            with self._progress:
                self._committed += 1
                self._progress.notify_all()

    def stop(self):
        # The runner stops reading the action logs before calling stop.
        with self._enqueue_lock:
            self._closed.set()
        # Only a stalled writer expires. Each durable acknowledgement starts
        # a new idle window, irrespective of the number of queued actions.
        with self._progress:
            while not self._finished:
                before = self._committed
                if not self._progress.wait_for(
                    lambda: self._finished or self._committed != before,
                    timeout=self.DRAIN_TIMEOUT,
                ):
                    self._worker_error = "activity drain timed out"
                    self._aborted.set()
                    raise LocalGraphMemoryIncomplete(self._worker_error)
        self._worker_thread.join()
        if error := self._producer_error or self._worker_error:
            raise LocalGraphMemoryIncomplete(error)

    def get_stats(self) -> dict:
        return {
            "graph_id": self.graph_id,
            "queued": self._queue.qsize(),
            "committed": self._committed,
            "total": self._total,
            # Closing the producer still leaves an active drain. A failed
            # consumer can also exit before the final simulation round.
            "running": self._worker_thread.is_alive() and not self._worker_error and not self._aborted.is_set(),
        }
