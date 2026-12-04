from threading import Event
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.api import graph as graph_api
from app.services.local_graph_memory_updater import LocalGraphMemoryIncomplete, LocalGraphMemoryUpdater
from app.services.simulation_runner import RunnerStatus, SimulationRunner, SimulationRunState
from app.services.zep_graph_memory_updater import ZepGraphMemoryManager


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
    monkeypatch.setattr(ZepGraphMemoryManager, "_updaters", {})
    monkeypatch.setattr(SimulationRunner, "_graph_memory_enabled", {simulation_id: True})
    state = SimulationRunState(
        simulation_id=simulation_id,
        local_graph_id=graph_id,
        graph_memory_incomplete=True,
        runner_status=RunnerStatus.FAILED,
    )
    monkeypatch.setattr(SimulationRunner, "get_run_state", classmethod(lambda cls, key: state))
    monkeypatch.setattr(graph_api, "SimulationManager", lambda: SimpleNamespace(list_simulations=list))

    updater = ZepGraphMemoryManager.create_updater(simulation_id, graph_id, local_client=client)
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
            ZepGraphMemoryManager.stop_updater(simulation_id)

        assert graph_api._active_graph_consumers(graph_id) == [simulation_id]
    finally:
        release.set()
        updater._worker_thread.join(timeout=5)

    assert graph_api._active_graph_consumers(graph_id) == []
    assert ZepGraphMemoryManager.get_updater(simulation_id) is None
    with pytest.raises(LocalGraphMemoryIncomplete):
        SimulationRunner.stop_simulation(simulation_id)
    assert state.runner_status == RunnerStatus.FAILED
