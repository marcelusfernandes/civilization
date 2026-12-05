from types import SimpleNamespace

import pytest

from app import create_app
from app.api import graph as graph_api
from app.api import report as report_api
from app.api import simulation as simulation_api
from app.models.project import ProjectManager, ProjectStatus
from app.services.graph.client import GraphServiceError
from app.services.graph.lifecycle import new_local_graph_id
from app.services.simulation_manager import SimulationManager
from app.services.simulation_runner import RunnerStatus


@pytest.fixture(params=[None, "zh", "zh-CN"], ids=["headerless", "zh", "zh-CN"])
def client(tmp_path, monkeypatch, request):
    monkeypatch.setattr(ProjectManager, "PROJECTS_DIR", str(tmp_path / "projects"))
    monkeypatch.setattr(SimulationManager, "SIMULATION_DATA_DIR", str(tmp_path / "simulations"))
    app = create_app()
    app.config.update(TESTING=True)
    client = app.test_client()
    if request.param is not None:
        client.environ_base["HTTP_ACCEPT_LANGUAGE"] = request.param
    return client


@pytest.fixture
def queued_workers(monkeypatch):
    workers = []

    class QueuedWorker:
        def __init__(self, *, target, daemon):
            assert daemon
            self.target = target

        def start(self):
            workers.append(self.target)

    monkeypatch.setattr(graph_api.threading, "Thread", QueuedWorker)
    return workers


def _project(status):
    project = ProjectManager.create_project(name="源文档")
    project.simulation_requirement = "既存の要件"
    project.ontology = {"entity_types": [], "edge_types": []}
    project.status = status
    if status == ProjectStatus.GRAPH_COMPLETED:
        project.graph_id = new_local_graph_id()
        project.graph_provider = "graphiti"
    ProjectManager.save_project(project)
    ProjectManager.save_extracted_text(project.project_id, "原始文本。")
    return project


def test_english_graph_build_progress_and_service_timeout(client, queued_workers, monkeypatch):
    project = _project(ProjectStatus.ONTOLOGY_GENERATED)
    monkeypatch.setattr(graph_api, "_local_graph_client", lambda graph_id: object())

    def build_graph(_client, _ontology, chunks, *, project_id, on_progress):
        assert project_id == project.project_id
        assert chunks == ["原始文本。"]
        on_progress(1, 2)
        data = client.get(status_url).json["data"]
        assert data["progress"] == 52
        assert data["status"] == "processing"
        assert data["message"] == "Ingested 1 of 2 text chunks"
        raise GraphServiceError("Graph request timed out", code="graph_timeout")

    monkeypatch.setattr(graph_api, "build_local_graph", build_graph)
    response = client.post("/api/graph/build", json={"project_id": project.project_id})
    assert response.status_code == 200
    status_url = f"/api/graph/task/{response.json['data']['task_id']}"
    data = client.get(status_url).json["data"]
    assert data["status"] == "pending"
    assert data["task_type"].startswith("Build graph: ")

    queued_workers.pop()()
    data = client.get(status_url).json["data"]
    assert data["status"] == "failed"
    assert data["message"].startswith("Build failed: ")
    assert "timed out" in data["message"]


def test_english_prepare_progress_and_failure(client, queued_workers, monkeypatch):
    project = _project(ProjectStatus.GRAPH_COMPLETED)
    manager = SimulationManager()
    state = manager.create_simulation(project_id=project.project_id, graph_id=project.graph_id)

    reader = SimpleNamespace(
        filter_defined_entities=lambda **kwargs: SimpleNamespace(filtered_count=1, entity_types={"Student"})
    )
    monkeypatch.setattr(simulation_api, "_local_entity_reader", lambda *args, **kwargs: reader)

    def prepare(_manager, *, progress_callback, simulation_requirement, document_text, **kwargs):
        assert simulation_requirement == "既存の要件"
        assert document_text == "原始文本。"
        progress_callback("generating_profiles", 50, "Creating a profile", current=1, total=2)
        data = client.post("/api/simulation/prepare/status", json={"task_id": task_id}).json["data"]
        assert data["status"] == "processing"
        assert data["progress"] == 45
        assert data["message"] == "[2/4] Generating Agent Profiles: 1/2 - Creating a profile"
        assert data["progress_detail"]["current_stage"] == "generating_profiles"
        raise RuntimeError("Profile generation is unavailable")

    monkeypatch.setattr(SimulationManager, "prepare_simulation", prepare)
    response = client.post("/api/simulation/prepare", json={"simulation_id": state.simulation_id})
    assert response.status_code == 200
    task_id = response.json["data"]["task_id"]
    queued_workers.pop()()

    data = client.post("/api/simulation/prepare/status", json={"task_id": task_id}).json["data"]
    assert data["status"] == "failed"
    assert data["message"] == "Task failed"
    assert data["error"] == "Profile generation is unavailable"


def test_english_interview_timeout_preserves_question(client, monkeypatch):
    monkeypatch.setattr(simulation_api.SimulationRunner, "check_env_alive", lambda _: True)

    def interview(**kwargs):
        assert kwargs["prompt"] == (
            "Answer in text without calling any tools. Consider your persona, memories and past actions: "
            "どう思いますか？"
        )
        raise TimeoutError("The simulator did not reply")

    monkeypatch.setattr(simulation_api.SimulationRunner, "interview_agent", interview)
    response = client.post(
        "/api/simulation/interview",
        json={"simulation_id": "sim_test", "agent_id": 0, "prompt": "どう思いますか？"},
    )
    assert response.status_code == 504
    assert response.json["error"] == "Interview response timed out: The simulator did not reply"


def test_english_report_progress_and_failure(client, queued_workers, monkeypatch):
    project = _project(ProjectStatus.GRAPH_COMPLETED)
    state = SimulationManager().create_simulation(project_id=project.project_id, graph_id=project.graph_id)
    monkeypatch.setattr(
        report_api.SimulationRunner,
        "get_run_state",
        lambda _: SimpleNamespace(
            runner_status=RunnerStatus.COMPLETED,
            local_graph_id=project.graph_id,
            graph_memory_incomplete=False,
        ),
    )
    monkeypatch.setattr(report_api, "_local_report_tools", lambda *args, **kwargs: object())

    class Agent:
        def __init__(self, **kwargs):
            assert kwargs["simulation_requirement"] == "既存の要件"
            data = client.post("/api/report/generate/status", json={"task_id": task_id}).json["data"]
            assert data["message"] == "Initializing Report Agent..."

        def generate_report(self, *, progress_callback, report_id):
            progress_callback("planning", 25, "Building the outline")
            data = client.post("/api/report/generate/status", json={"task_id": task_id}).json["data"]
            assert data["status"] == "processing"
            assert data["progress"] == 25
            assert data["message"] == "[planning] Building the outline"
            raise RuntimeError("Report generation is unavailable")

    monkeypatch.setattr(report_api, "ReportAgent", Agent)
    response = client.post(
        "/api/report/generate",
        json={"simulation_id": state.simulation_id, "force_regenerate": True},
    )
    assert response.status_code == 200
    task_id = response.json["data"]["task_id"]
    queued_workers.pop()()

    data = client.post("/api/report/generate/status", json={"task_id": task_id}).json["data"]
    assert data["status"] == "failed"
    assert data["message"] == "Task failed"
    assert data["error"] == "Report generation is unavailable"


def test_interview_prompt_preserves_previously_prefixed_questions():
    question = "どう思いますか？"
    legacy = "结合你的人设、所有的过往记忆与行动，不调用任何工具直接用文本回复我：" + question
    prefixed = simulation_api.optimize_interview_prompt(question)
    assert simulation_api.optimize_interview_prompt(prefixed) == prefixed
    assert simulation_api.optimize_interview_prompt(legacy) == legacy
