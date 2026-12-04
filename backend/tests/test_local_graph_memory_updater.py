from threading import Event, Thread
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.api import graph as graph_api
from app.services.graph.client import GraphServiceError
from app.services.local_graph_memory_updater import LocalGraphMemoryIncomplete, LocalGraphMemoryUpdater
from app.services.simulation_runner import RunnerStatus, SimulationRunner, SimulationRunState
from app.services.graph_memory_manager import GraphMemoryManager


def test_graph_mutations_wait_for_timed_out_worker(monkeypatch):
    entered = Event()
    release = Event()
    simulation_id, graph_id = "sim_timeout", "local_timeout"

    class DelayedClient:
        def ingest(self, operation, payload):
            assert operation == "append_activity"
            entered.set()
            assert release.wait(5)
            return {"episode_uuid": str(uuid4())}

    client = DelayedClient()
    client.graph_id = graph_id
    monkeypatch.setattr(LocalGraphMemoryUpdater, "DRAIN_TIMEOUT", 0.01)
    monkeypatch.setattr(GraphMemoryManager, "_updaters", {})
    monkeypatch.setattr(SimulationRunner, "_graph_memory_enabled", {simulation_id: True})
    state = SimulationRunState(
        simulation_id=simulation_id,
        local_graph_id=graph_id,
        graph_memory_incomplete=True,
        runner_status=RunnerStatus.FAILED,
    )
    monkeypatch.setattr(SimulationRunner, "get_run_state", classmethod(lambda cls, key: state))
    monkeypatch.setattr(graph_api, "SimulationManager", lambda: SimpleNamespace(list_simulations=list))

    updater = GraphMemoryManager.create_updater(simulation_id, graph_id, local_client=client)
    try:
        updater.add_activity_from_dict({
            "timestamp": "2025-02-04T11:30:00-03:00",
            "agent_id": 1,
            "agent_name": "Ada Example",
            "action_type": "CREATE_POST",
            "action_args": {"content": "Synthetic example"},
            "round": 1,
        }, "twitter", position=0)
        assert entered.wait(5)
        with pytest.raises(LocalGraphMemoryIncomplete, match="activity drain timed out"):
            GraphMemoryManager.stop_updater(simulation_id)

        assert graph_api._active_graph_consumers(graph_id) == [simulation_id]
    finally:
        release.set()
        updater._worker_thread.join(timeout=5)

    assert graph_api._active_graph_consumers(graph_id) == []
    assert GraphMemoryManager.get_updater(simulation_id) is None
    with pytest.raises(LocalGraphMemoryIncomplete):
        SimulationRunner.stop_simulation(simulation_id)
    assert state.runner_status == RunnerStatus.FAILED


def activity(content="Synthetic activity", **fields):
    return {
        "timestamp": "2025-02-04T11:30:00-03:00",
        "agent_id": 1,
        "agent_name": "Ada Example",
        "action_type": "CREATE_POST",
        "action_args": {"content": content},
        "round": 1,
        **fields,
    }


@pytest.mark.parametrize("transient_status", [None, 429, 503])
def test_activity_retry_preserves_identity_time_and_provenance(transient_status):
    writes = []

    def ingest(operation, payload):
        assert operation == "append_activity"
        writes.append(payload)
        if len(writes) == 1:
            raise GraphServiceError("retry", status=transient_status, code="graph_timeout")
        return {"episode_uuid": str(uuid4())}

    updater = LocalGraphMemoryUpdater(SimpleNamespace(graph_id="local_test", ingest=ingest), "sim-test")
    updater.start()
    updater.add_activity_from_dict(activity(success=False), "twitter", position=0)
    updater.add_activity_from_dict(activity(action_type="DO_NOTHING"), "reddit", position=0)
    updater.add_activity_from_dict(activity(), "reddit", position=14)
    updater.stop()

    assert len(writes) == 2 and writes[0] == writes[1]
    assert writes[0]["reference_time"] == "2025-02-04T14:30:00+00:00"
    assert writes[0]["platform"] == "reddit" and writes[0]["simulation_id"] == "sim-test"
    assert writes[0]["text"].startswith("[2025-02-04T14:30:00+00:00] [reddit round 1] Ada Example:")
    assert updater.get_stats()["committed"] == 1


@pytest.mark.parametrize("status, attempts", [(403, 1), (503, 3)])
def test_failed_activity_keeps_the_writer_visible(status, attempts, monkeypatch):
    calls = []

    def ingest(operation, payload):
        calls.append(operation)
        raise GraphServiceError("failure", status=status, code="graph_unavailable")

    monkeypatch.setattr(GraphMemoryManager, "_updaters", {})
    client = SimpleNamespace(graph_id="local_test", ingest=ingest)
    updater = GraphMemoryManager.create_updater("sim-test", client.graph_id, local_client=client)
    updater.add_activity_from_dict(activity(), "twitter", position=0)

    with pytest.raises(LocalGraphMemoryIncomplete, match="graph_unavailable"):
        GraphMemoryManager.stop_updater("sim-test")
    assert calls == ["append_activity"] * attempts
    assert GraphMemoryManager.get_updater("sim-test") is updater
    assert GraphMemoryManager.discard_inactive_updater("sim-test")


def test_pending_enqueue_and_stop_drain_the_tail(monkeypatch):
    enqueue_entered, release_enqueue, drained = Event(), Event(), Event()
    writes = []

    def ingest(_operation, payload):
        writes.append(payload)
        return {"episode_uuid": str(uuid4())}

    updater = LocalGraphMemoryUpdater(SimpleNamespace(graph_id="local_test", ingest=ingest), "sim-test")
    put = updater._queue.put

    def blocked_put(item, **kwargs):
        enqueue_entered.set()
        assert release_enqueue.wait(5)
        put(item, **kwargs)

    def stop():
        updater.stop()
        drained.set()

    monkeypatch.setattr(updater._queue, "put", blocked_put)
    updater.start()
    producer = Thread(target=updater.add_activity_from_dict, args=(activity(), "twitter"), kwargs={"position": 0})
    waiter = Thread(target=stop)
    producer.start()
    try:
        assert enqueue_entered.wait(5)
        waiter.start()
        assert not drained.wait(0.05)
    finally:
        release_enqueue.set()
        producer.join(5)
        if waiter.ident is not None:
            waiter.join(5)
    assert drained.is_set()
    assert len(writes) == 1


def test_oversized_activity_is_rejected_before_writing():
    def unexpected(*args):
        pytest.fail("An oversized activity must fail before writing")

    updater = LocalGraphMemoryUpdater(SimpleNamespace(graph_id="local_test", ingest=unexpected), "sim-test")
    updater.start()
    updater.add_activity_from_dict(activity("x" * updater.MAX_TEXT_BYTES), "twitter", position=0)
    with pytest.raises(LocalGraphMemoryIncomplete, match="invalid activity log entry"):
        updater.stop()
