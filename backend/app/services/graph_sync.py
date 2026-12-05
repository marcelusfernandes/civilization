"""Reconcile a completed simulation's original log offsets with Graphiti receipts."""

from dataclasses import dataclass, field
from hashlib import sha256
import json
from pathlib import Path
from uuid import NAMESPACE_URL, UUID, uuid5

from ._historical_graph_activity import historical_episode_text
from .graph.client import ProjectGraphClient
from .local_graph_memory_updater import LocalGraphMemoryIncomplete, LocalGraphMemoryUpdater


@dataclass
class GraphSync:
    run_id: str | None = None
    offsets: dict[str, int] = field(default_factory=dict)
    total: int = 0
    committed: int = 0
    resumable: bool = False
    replaying: bool = False
    log_digests: dict[str, str] = field(default_factory=dict)
    verifying: bool = False

    def snapshot(self, updater=None, *, failed=False):
        if self.replaying and self.verifying:
            # A lost reply can leave the local checkpoint behind Neo4j.
            return {"total": self.total, "committed": None, "pending": None, "writing": False, "can_resume": False}
        stats = updater.get_stats() if updater else {}
        total = stats.get("total", self.total)
        committed = stats.get("committed", self.committed)
        return {
            "total": total, "committed": committed, "pending": total - committed,
            "writing": not failed and total > committed and (self.replaying or stats.get("running", False)),
            "can_resume": failed and self.resumable and not self.replaying,
        }

    def capture(self, updater):
        if updater:
            stats = updater.get_stats()
            self.total, self.committed = stats["total"], stats["committed"]
            self.log_digests = updater.log_digests


def _logged_actions(directory, state, writer):
    """Read just this run. Reject truncated, ambiguous or mismatched logs before writing."""
    offsets = state.graph_sync.offsets
    for platform in ("twitter", "reddit"):
        count = getattr(state, f"{platform}_actions_count")
        if not getattr(state, f"{platform}_completed"):
            if count or platform in offsets:
                raise LocalGraphMemoryIncomplete("platform did not finish")
            continue
        start = offsets.get(platform, 0)
        seen = eligible = 0
        ended = False
        with (directory / platform / "actions.jsonl").open("rb") as stream:
            stream.seek(start)
            while True:
                position = stream.tell()
                line = stream.readline()
                if not line:
                    break
                if ended or not line.endswith(b"\n"):
                    raise LocalGraphMemoryIncomplete("ambiguous or truncated action log")
                data = json.loads(line)
                if not isinstance(data, dict):
                    raise LocalGraphMemoryIncomplete("invalid action log")
                if "event_type" in data:
                    if data["event_type"] == "simulation_end":
                        ended = True
                        if data.get("total_actions", count) not in {count, eligible}:
                            raise LocalGraphMemoryIncomplete("action count mismatch")
                    continue
                seen += 1
                if writer.eligible(data):
                    writer.track_action(data, platform, position)
                    eligible += 1
                    yield writer.make_activity(data, platform, position), data
        if not ended or seen != count:
            raise LocalGraphMemoryIncomplete("action log is incomplete")


def _receipt(group, activity, *, text=None):
    # Match the private service's activity_episode_uuid and canonical digest.
    uid = uuid5(NAMESPACE_URL, f"civilization:activity:{group}:{activity['activity_id']}")
    canonical = json.dumps(
        [
            activity["simulation_id"], activity["run_id"], activity["platform"],
            activity["text"] if text is None else text, activity["reference_time"],
        ],
        separators=(",", ":"), allow_nan=False,
    )
    return str(uid), sha256(canonical.encode()).hexdigest()


def reconcile(directory: Path, state, client: ProjectGraphClient, save):
    sync = state.graph_sync
    scope = {"simulation_id": state.simulation_id, "run_id": sync.run_id}
    result = client.ingest("activity_status", scope)
    run_id = UUID(result["run_id"]).hex
    if sync.run_id and sync.run_id != run_id:
        raise LocalGraphMemoryIncomplete("activity run changed")
    writer = LocalGraphMemoryUpdater(client, state.simulation_id)
    writer.run_id = run_id
    group = "civ_" + sha256(client.graph_id.encode()).hexdigest()
    receipts = result["receipts"]
    if not isinstance(receipts, dict) or len(receipts) < sync.committed:
        raise LocalGraphMemoryIncomplete("graph receipts disagree with the action logs")

    expected = {}
    pending = []
    for activity, data in _logged_actions(directory, state, writer):
        uid, digest = _receipt(group, activity)
        if uid in expected:
            raise LocalGraphMemoryIncomplete("duplicate action identity")
        if uid not in receipts:
            writer.validate_activity_text(activity)
            pending.append((uid, activity))
        elif receipts[uid] != digest:
            # Legacy text is used only to reproduce the digest of an existing
            # receipt. Missing episodes always use the English payload.
            historical_text = historical_episode_text(data, activity["platform"], activity["reference_time"])
            _, digest = _receipt(group, activity, text=historical_text)
            if receipts[uid] != digest:
                raise LocalGraphMemoryIncomplete("graph receipts disagree with the action logs")
        expected[uid] = digest

    if (
        not expected or receipts.keys() - expected.keys()
        or (sync.run_id and (sync.total != len(expected) or sync.log_digests != writer.log_digests))
    ):
        raise LocalGraphMemoryIncomplete("graph receipts disagree with the action logs")

    sync.run_id, sync.total, sync.committed = run_id, len(expected), len(receipts)
    sync.log_digests = writer.log_digests
    sync.verifying = False
    save(state)
    for uid, activity in sorted(pending, key=lambda row: row[1]["reference_time"]):
        if writer.append(activity) != uid:
            raise LocalGraphMemoryIncomplete("unexpected activity acknowledgement")
        sync.committed += 1
        save(state)
    # Even after an ambiguous network response, only durable matching data
    # can release the report barrier.
    scope["run_id"] = run_id
    if client.ingest("activity_status", scope) != {"run_id": run_id, "receipts": expected}:
        raise LocalGraphMemoryIncomplete("final receipt verification failed")
