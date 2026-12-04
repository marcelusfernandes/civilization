from concurrent.futures import ThreadPoolExecutor
from threading import Event
from types import SimpleNamespace

import pytest

from app import create_app
from app.api import graph as graph_api, simulation as simulation_api
from app.config import Config
from app.models.project import ProjectManager, ProjectStatus
from app.services.graph.lifecycle import new_local_graph_id
from app.services.simulation_runner import RunnerStatus
from app.utils.zep_lifecycle import register_graph_reader, unregister_graph_reader


@pytest.fixture
def local_app(tmp_path, monkeypatch):
    monkeypatch.setattr(ProjectManager, "PROJECTS_DIR", str(tmp_path / "projects"))
    monkeypatch.setattr(Config, "ZEP_API_KEY", None)

    def unexpected(*args, **kwargs):
        raise AssertionError("The local lifecycle must not call Zep")

    monkeypatch.setattr(graph_api, "GraphBuilderService", unexpected)
    monkeypatch.setattr(simulation_api, "ZepEntityReader", unexpected)
    app = create_app()
    app.config.update(TESTING=True, GRAPH_PROVIDER="graphiti")
    return app


def saved_graph(provider, graph_id):
    project = ProjectManager.create_project()
    project.status = ProjectStatus.GRAPH_COMPLETED
    project.ontology = {"entity_types": [], "edge_types": []}
    project.graph_id = graph_id
    project.graph_provider = provider
    ProjectManager.save_project(project)
    return project


def test_local_inspector_lease_and_active_consumers_block_mutation(local_app, monkeypatch):
    project = saved_graph("graphiti", new_local_graph_id())
    graph_id = project.graph_id
    project_url = f"/api/graph/project/{project.project_id}"
    graph_delete = f"/api/graph/delete/{graph_id}"
    calls = []
    active = []
    read_started, finish_read = Event(), Event()

    class GraphReads:
        def __init__(self, client):
            assert client == graph_id

        def graph_data(self):
            read_started.set()
            assert finish_read.wait(timeout=10)
            return {"graph_id": graph_id, "nodes": [], "edges": [], "node_count": 0, "edge_count": 0}

        def delete(self):
            calls.append(graph_id)
            return True

    monkeypatch.setattr(graph_api, "ProjectGraphReads", GraphReads)
    monkeypatch.setattr(graph_api, "_local_graph_client", lambda graph_id: graph_id)
    monkeypatch.setattr(
        graph_api, "SimulationManager", lambda: SimpleNamespace(list_simulations=lambda: active),
    )
    monkeypatch.setattr(
        graph_api.SimulationRunner, "get_run_state",
        lambda simulation_id: SimpleNamespace(runner_status=RunnerStatus.RUNNING),
    )

    client = local_app.test_client()
    with ThreadPoolExecutor() as pool:
        reading = pool.submit(local_app.test_client().get, f"/api/graph/data/{graph_id}")
        try:
            assert read_started.wait(timeout=10)
            assert client.delete(graph_delete).status_code == 409
            assert client.post(project_url + "/reset").status_code == 409
            assert calls == []
        finally:
            finish_read.set()
        assert reading.result(timeout=10).status_code == 200

    active.append(SimpleNamespace(simulation_id="active-simulation", graph_id=graph_id))
    denied = client.delete(project_url)
    assert denied.status_code == 409
    assert "active-simulation" in denied.json["error"]
    active.clear()

    register_graph_reader(graph_id, "active-report")
    try:
        denied = client.delete(graph_delete)
        assert denied.status_code == 409
        assert "active-report" in denied.json["error"]
        assert calls == []
    finally:
        unregister_graph_reader(graph_id, "active-report")

    assert client.delete(project_url).status_code == 200
    assert client.delete(project_url).status_code == 404
    assert client.delete(graph_delete).status_code == 404
    assert calls == [graph_id]


def test_local_mode_keeps_legacy_graph_references_and_guards_cloud_routes(local_app, monkeypatch):
    project = saved_graph(None, "civilization_legacy")
    local = saved_graph("graphiti", new_local_graph_id())
    conflicting_ref = saved_graph(None, new_local_graph_id())
    client = local_app.test_client()
    project_url = f"/api/graph/project/{project.project_id}"

    for request in (
        client.post(project_url + "/reset"),
        client.delete(project_url),
        client.delete(f"/api/graph/delete/{project.graph_id}"),
    ):
        assert request.status_code == 503
        assert request.json["code"] == "legacy_graph_requires_zep"
    assert client.get(f"/api/graph/data/{project.graph_id}").status_code == 500
    assert ProjectManager.get_project(project.project_id).graph_id == project.graph_id
    assert client.delete(f"/api/graph/delete/{conflicting_ref.graph_id}").status_code == 409
    assert client.get(f"/api/graph/data/{conflicting_ref.graph_id}").status_code == 409
    assert client.get("/api/graph/data/unknown").status_code == 404

    # A request that supplies a cloud ID cannot make a local project eligible.
    assert client.post("/api/simulation/create", json={
        "project_id": local.project_id, "graph_id": project.graph_id,
    }).status_code == 409
    for path in (
        f"/api/simulation/entities/{local.graph_id}",
        f"/api/simulation/entities/{local.graph_id}/entity-1",
        f"/api/simulation/entities/{local.graph_id}/by-type/Person",
    ):
        assert client.get(path).status_code == 409
    assert client.post("/api/report/tools/statistics", json={"graph_id": local.graph_id}).status_code == 409

    # Exercise old/crafted simulation state and a configured cloud key too.
    monkeypatch.setattr(Config, "ZEP_API_KEY", "synthetic")
    monkeypatch.setattr(
        simulation_api, "SimulationManager",
        lambda: SimpleNamespace(get_simulation=lambda _: SimpleNamespace(
            graph_id=local.graph_id, project_id=project.project_id,
        )),
    )
    assert client.post("/api/simulation/prepare", json={"simulation_id": "sim-local"}).status_code == 409
    assert client.post("/api/simulation/start", json={"simulation_id": "sim-local"}).status_code == 409
