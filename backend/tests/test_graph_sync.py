import json
from hashlib import sha256
from threading import Event
from time import sleep
from types import SimpleNamespace
from uuid import NAMESPACE_URL, uuid4, uuid5

import pytest
from flask import Flask

from app.api import simulation as api
from app.services.graph.client import GraphServiceError
from app.services.graph_memory_manager import GraphMemoryManager
from app.services.graph_sync import GraphSync, reconcile
from app.services.local_graph_memory_updater import LocalGraphMemoryIncomplete, LocalGraphMemoryUpdater
from app.services.simulation_runner import RunnerStatus, SimulationRunner, SimulationRunState


def action(index):
    return dict(action_type="CREATE_POST", agent_id=1, agent_name="Synthetic",
                action_args={"content": f"Olá {index}"}, round=index,
                timestamp=f"2025-01-01T02:00:0{index}+00:00")


def test_successful_writes_extend_the_idle_window():
    def ingest(*args):
        sleep(0.04)
        return {"episode_uuid": str(uuid4())}

    writer = LocalGraphMemoryUpdater(SimpleNamespace(graph_id="local_test", ingest=ingest), "sim_test")
    writer.DRAIN_TIMEOUT = 0.2
    for index in range(8):
        writer.add_activity_from_dict(action(index), "twitter", position=index)
    writer.start()
    writer.stop()
    assert writer.get_stats()["committed"] == 8


def test_failed_worker_stops_reporting_writes_while_rounds_continue():
    def reject(*args):
        raise GraphServiceError("rejected", status=403)

    writer = LocalGraphMemoryUpdater(SimpleNamespace(graph_id="local_test", ingest=reject), "sim_test")
    sync = GraphSync(run_id=writer.run_id)
    writer.start()
    writer.add_activity_from_dict(action(1), "twitter", position=0)
    writer._worker_thread.join(5)
    assert not writer._worker_thread.is_alive()
    writer.add_activity_from_dict(action(2), "twitter", position=42)
    assert sync.snapshot(writer) == dict(total=2, committed=0, pending=2, writing=False, can_resume=False)
    with pytest.raises(LocalGraphMemoryIncomplete):
        writer.stop()


class Receipts:
    graph_id = "local_synthetic"

    def __init__(self):
        self.run_id = uuid4().hex
        self.receipts = {}
        self.written = []
        self.payloads = []
        self.group = "civ_" + sha256(self.graph_id.encode()).hexdigest()

    def ingest(self, operation, payload):
        assert payload["simulation_id"] == "sim_test"
        assert payload["run_id"] in {None, self.run_id}
        if operation == "activity_status":
            return {"run_id": self.run_id, "receipts": dict(self.receipts)}
        assert operation == "append_activity"
        uid = str(uuid5(NAMESPACE_URL, f"civilization:activity:{self.group}:{payload['activity_id']}"))
        canonical = json.dumps(
            [payload[key] for key in ("simulation_id", "run_id", "platform", "text", "reference_time")],
            separators=(",", ":"), allow_nan=False,
        )
        digest = sha256(canonical.encode("utf-8")).hexdigest()
        if uid in self.receipts:
            assert self.receipts[uid] == digest
        else:
            self.receipts[uid] = digest
            self.written.append(uid)
            self.payloads.append(payload)
        return {"episode_uuid": uid}


def append_historical_post(client, writer, index, position, platform="twitter"):
    activity = writer.make_activity(action(index), platform, position)
    activity["text"] = (
        f"[2025-01-01T02:00:0{index}+00:00] [{platform} round {index}] "
        f"Synthetic: 发布了一条帖子：「Olá {index}」"
    )
    client.ingest("append_activity", activity)


@pytest.fixture
def run(tmp_path, monkeypatch):
    monkeypatch.setattr(SimulationRunner, "RUN_STATE_DIR", str(tmp_path))
    monkeypatch.setattr(SimulationRunner, "_run_states", {})
    monkeypatch.setattr(SimulationRunner, "_graph_memory_enabled", {})
    monkeypatch.setattr(GraphMemoryManager, "_updaters", {})
    client = Receipts()
    writer = LocalGraphMemoryUpdater(client, "sim_test")
    writer.run_id = client.run_id
    directory = tmp_path / "sim_test"
    folder = directory / "twitter"
    folder.mkdir(parents=True)
    with (folder / "actions.jsonl").open("wb") as log:
        log.write(b'{"event_type":"simulation_end"}\n')
        start = log.tell()
        for i in range(3):
            writer.track_action(action(i), "twitter", log.tell())
            if i == 0:
                append_historical_post(client, writer, i, log.tell())
            log.write((json.dumps(action(i), ensure_ascii=False) + "\r\n").encode())
        log.write(b'{"event_type":"simulation_end","total_actions":3}\n')
    state = SimulationRunState(
        "sim_test", runner_status=RunnerStatus.FAILED, local_graph_id=client.graph_id,
        graph_memory_incomplete=True, twitter_completed=True, twitter_actions_count=3,
        current_round=3, total_rounds=3,
        graph_sync=GraphSync(client.run_id, {"twitter": start}, 3, 1, True, log_digests=writer.log_digests),
    )
    client.written.clear()
    client.payloads.clear()
    SimulationRunner._save_run_state(state)
    return directory, state, client


def test_reconcile_skips_committed_rows_and_survives_lost_reply(run):
    directory, state, client = run
    ingest = client.ingest
    historical = dict(client.receipts)
    attempts = []

    def ambiguous(operation, payload):
        response = ingest(operation, payload)
        if operation == "append_activity":
            attempts.append(payload)
            raise GraphServiceError("lost", status=504)
        return response

    client.ingest = ambiguous
    with pytest.raises(GraphServiceError):
        reconcile(directory, state, client, SimulationRunner._save_run_state)
    assert len(attempts) == LocalGraphMemoryUpdater.ATTEMPTS
    assert all(payload == attempts[0] for payload in attempts)
    client.ingest = ingest
    restored = SimulationRunner._load_run_state("sim_test")
    reconcile(directory, restored, client, SimulationRunner._save_run_state)
    assert restored.graph_sync.committed == 3
    assert len(client.written) == 2
    assert {
        uid: client.receipts[uid] for uid in historical
    } == historical
    assert [payload["text"] for payload in client.payloads] == [
        f'[2025-01-01T02:00:0{i}+00:00] [twitter round {i}] Synthetic: Published a post: "Olá {i}"'
        for i in (1, 2)
    ]
    assert "graph_sync_checkpoint" not in restored.to_dict()
    assert client.run_id not in json.dumps(restored.to_dict())


@pytest.mark.parametrize("problem", ["conflict", "truncated", "missing", "count", "wrong_run", "pending_changed"])
def test_reconcile_conflicts_fail_before_any_write(run, problem):
    directory, state, client = run
    log = directory / "twitter" / "actions.jsonl"
    if problem == "conflict":
        client.receipts[next(iter(client.receipts))] = "invalid"
    elif problem == "pending_changed":
        log.write_bytes(log.read_bytes().replace("Olá 2".encode(), "Olá 9".encode()))
    elif problem == "truncated":
        log.write_bytes(log.read_bytes()[:-1])
    elif problem == "missing":
        log.unlink()
    elif problem == "count":
        state.twitter_actions_count = 10
    else:
        original = client.ingest
        client.ingest = lambda op, data: dict(original(op, data), run_id=uuid4().hex)
    with pytest.raises((LocalGraphMemoryIncomplete, OSError)):
        reconcile(directory, state, client, SimulationRunner._save_run_state)
    assert not client.written
    assert state.graph_memory_incomplete


def test_legacy_run_discovers_namespace_and_skips_every_verified_action(run):
    directory, state, client = run
    log = directory / "twitter" / "actions.jsonl"
    log.write_bytes(log.read_bytes().split(b"\n", 1)[1])
    writer = LocalGraphMemoryUpdater(client, "sim_test")
    writer.run_id = client.run_id
    client.receipts.clear()
    with log.open("rb") as stream:
        for index in range(3):
            append_historical_post(client, writer, index, stream.tell())
            stream.readline()
    client.written.clear()
    client.payloads.clear()
    historical = dict(client.receipts)
    state.graph_sync = None
    state.error = "Graph memory finalization failed: activity drain timed out"
    SimulationRunner._save_run_state(state)
    restored = SimulationRunner._load_run_state("sim_test")
    assert restored.graph_sync.resumable and restored.graph_sync.run_id is None
    reconcile(directory, restored, client, SimulationRunner._save_run_state)
    assert restored.graph_sync.committed == 3
    assert restored.graph_sync.run_id == client.run_id
    assert client.receipts == historical
    assert not client.written


def test_resume_route_claims_once_and_publishes_verified_result(run, monkeypatch):
    directory, state, client = run
    simulation = SimpleNamespace(graph_id=client.graph_id, project_id="proj_test")
    project = SimpleNamespace(graph_id=client.graph_id, status=api.ProjectStatus.GRAPH_COMPLETED)
    monkeypatch.setattr(api, "SimulationManager", lambda: SimpleNamespace(get_simulation=lambda sid: simulation))
    monkeypatch.setattr(api.ProjectManager, "get_project", lambda key: project)
    monkeypatch.setattr(api, "_require_local_graph_owner", lambda *a, **kw: None)
    monkeypatch.setattr(api, "_local_graph_client", lambda gid: client)
    done, entered, release = Event(), Event(), Event()

    def changed(sid, status, error=None):
        if status != RunnerStatus.STOPPING:
            done.set()

    monkeypatch.setattr(SimulationRunner, "_sync_simulation_status", staticmethod(changed))
    original = client.ingest

    def hold(op, data):
        if op == "append_activity":
            entered.set()
            assert release.wait(5)
        return original(op, data)

    client.ingest = hold
    app = Flask(__name__)
    app.add_url_rule("/<simulation_id>", view_func=api.resume_graph_sync, methods=["POST"])
    http = app.test_client()
    try:
        response = http.post("/sim_test")
        assert response.status_code == 202
        assert response.get_json()["data"]["graph_sync"] == dict(
            total=3, committed=None, pending=None, writing=False, can_resume=False,
        )
        assert entered.wait(5)
        assert state.runner_status == RunnerStatus.STOPPING
        assert state.to_dict()["graph_sync"] == dict(total=3, committed=1, pending=2, writing=True, can_resume=False)
        assert http.post("/sim_test").status_code == 409
        assert SimulationRunner._load_run_state("sim_test").runner_status == RunnerStatus.FAILED
    finally:
        release.set()
    assert done.wait(5)
    restored = SimulationRunner._load_run_state("sim_test")
    assert restored.runner_status == RunnerStatus.COMPLETED
    assert not restored.graph_memory_incomplete
    assert restored.to_dict()["graph_sync"]["pending"] == 0
    assert http.post("/sim_test").status_code == 409
    assert len(client.written) == 2


def test_mixed_platform_replay_preserves_receipts_and_orders_new_actions(tmp_path):
    client = Receipts()
    writer = LocalGraphMemoryUpdater(client, "sim_test")
    writer.run_id = client.run_id
    reddit_action = action(0) | {
        "action_type": "CREATE_COMMENT",
        "agent_name": "Zoë 山",
        "action_args": {"content": "Concordo 😊", "post_content": "Texto base", "post_author_name": "João"},
    }
    unknown_action = action(4) | {"action_type": "SYNTHETIC_ACTION"}
    platform_rows = {
        "twitter": [action(3), unknown_action],
        "reddit": [reddit_action, action(1), action(2)],
    }
    for platform, rows in platform_rows.items():
        folder = tmp_path / platform
        folder.mkdir()
        with (folder / "actions.jsonl").open("wb") as log:
            for data in rows:
                position = log.tell()
                writer.track_action(data, platform, position)
                if data is reddit_action:
                    client.ingest("append_activity", writer.make_activity(data, platform, position))
                elif data is unknown_action:
                    payload = writer.make_activity(data, platform, position)
                    payload["text"] = (
                        "[2025-01-01T02:00:04+00:00] [twitter round 4] "
                        "Synthetic: 执行了SYNTHETIC_ACTION操作"
                    )
                    client.ingest("append_activity", payload)
                elif data["round"] == 2:
                    append_historical_post(client, writer, 2, position, platform)
                log.write((json.dumps(data, ensure_ascii=False) + "\n").encode("utf-8"))
            log.write(b'{"event_type":"simulation_end"}\n')

    receipts_before = dict(client.receipts)
    assert client.payloads[1]["text"].endswith('Zoë 山: Commented on João\'s post "Texto base": "Concordo 😊"')
    client.payloads.clear()
    state = SimulationRunState(
        "sim_test", twitter_completed=True, twitter_actions_count=2,
        reddit_completed=True, reddit_actions_count=3, graph_memory_incomplete=True,
        graph_sync=GraphSync(client.run_id, {}, 5, 2, True, log_digests=writer.log_digests),
    )
    reconcile(tmp_path, state, client, lambda _: None)
    assert state.graph_sync.committed == 5
    assert {uid: client.receipts[uid] for uid in receipts_before} == receipts_before
    assert [(row["platform"], row["reference_time"], row["text"]) for row in client.payloads] == [
        ("reddit", "2025-01-01T02:00:01+00:00", '[2025-01-01T02:00:01+00:00] [reddit round 1] Synthetic: Published a post: "Olá 1"'),
        ("twitter", "2025-01-01T02:00:03+00:00", '[2025-01-01T02:00:03+00:00] [twitter round 3] Synthetic: Published a post: "Olá 3"'),
    ]
    reconcile(tmp_path, state, client, lambda _: None)
    assert len(client.payloads) == 2


def test_resume_keeps_reporting_blocked_if_final_receipts_change(run, monkeypatch):
    _, state, client = run
    monkeypatch.setattr(SimulationRunner, "_sync_simulation_status", lambda *args: None)
    original = client.ingest

    def corrupt_final_status(operation, payload):
        result = original(operation, payload)
        if operation == "activity_status" and client.written:
            uid = next(iter(result["receipts"]))
            result["receipts"][uid] = "unrecognized receipt"
        return result

    client.ingest = corrupt_final_status
    SimulationRunner._resume_graph_worker(state, client)
    assert state.runner_status == RunnerStatus.FAILED
    assert state.graph_memory_incomplete
    assert "final receipt verification failed" in state.error

    client.ingest = original
    SimulationRunner._resume_graph_worker(state, client)
    assert state.runner_status == RunnerStatus.COMPLETED
    assert not state.graph_memory_incomplete
    assert len(client.written) == 2
