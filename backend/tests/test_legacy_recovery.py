import json
from concurrent.futures import ThreadPoolExecutor
from zipfile import ZipFile

import pytest

from app import create_app
from app.api import graph as graph_api
from app.config import Config
from app.models.project import ProjectManager
from app.services.graph import legacy_recovery
from app.services.report_agent import ReportManager
from app.services.simulation_manager import SimulationManager
from app.services.simulation_runner import SimulationRunner


@pytest.fixture
def app(tmp_path, monkeypatch):
    for model, attr, directory in (
        (ProjectManager, "PROJECTS_DIR", "projects"),
        (SimulationManager, "SIMULATION_DATA_DIR", "simulations"),
        (SimulationRunner, "RUN_STATE_DIR", "simulations"),
        (ReportManager, "REPORTS_DIR", "reports"),
    ):
        monkeypatch.setattr(model, attr, str(tmp_path / directory))

    def no_cloud(*args, **kwargs):
        pytest.fail("Recovery must not construct a Zep client")

    monkeypatch.setattr(Config, "ZEP_API_KEY", "fixture-unused")
    monkeypatch.setattr(graph_api, "GraphBuilderService", no_cloud)
    app = create_app()
    app.config.update(TESTING=True, GRAPH_PROVIDER="graphiti")
    return app


def _legacy(tmp_path, project_id, **metadata):
    directory = tmp_path / "projects" / project_id
    directory.mkdir(parents=True)
    (directory / "project.json").write_text(json.dumps({
        "project_id": project_id,
        "name": "Saved project",
        "status": "graph_completed",
        "graph_id": "zep-fixture-" + project_id,
        "ontology": {"entity_types": [], "edge_types": []},
        "simulation_requirement": "Discuss the original source.",
        "older_metadata_field": "preserve in backup",
        **metadata,
    }), encoding="utf-8")
    return directory


def _snapshot(directory):
    return {
        path.relative_to(directory).as_posix(): path.read_bytes()
        for path in directory.rglob("*") if path.is_file()
    }


def _endpoint(project_id):
    return f"/api/graph/project/{project_id}/recovery"


def test_opt_in_failure_retry_backup_and_rollback(app, tmp_path, monkeypatch):
    legacy = _legacy(
        tmp_path, "proj_legacy", status="graph_building",
        graph_build_task_id="task_interrupted", zep_batch_id="batch-old",
        zep_batch_operation_id="operation-old",
    )
    (legacy / "files").mkdir()
    (legacy / "files" / "fixture.txt").write_text("Retained original upload.", encoding="utf-8")
    (legacy / "extracted_text.txt").write_text("Original extracted text.", encoding="utf-8")
    saved = _snapshot(legacy)
    client = app.test_client()
    endpoint = _endpoint("proj_legacy")

    assert client.get(endpoint).json["data"] == {
        "source": "extracted_text", "can_recover": True, "has_ontology": True,
        "has_batch": True, "simulation_count": 0, "reports": [], "copy_project_id": None,
    }
    assert _snapshot(legacy) == saved
    assert client.post(endpoint, json={"confirm": False}).status_code == 400
    assert client.post(endpoint, json={"confirm": "true"}).status_code == 400
    assert len(list(legacy.parent.iterdir())) == 1
    denied = client.post("/api/graph/build", json={"project_id": "proj_legacy", "force": True})
    assert denied.status_code == 409
    assert denied.json["code"] == "legacy_recovery_required"

    real_copy = legacy_recovery.copy2
    with monkeypatch.context() as patch:
        def fail_copy(*args):
            raise OSError("fixture backup failure")

        patch.setattr(legacy_recovery, "copy2", fail_copy)
        assert client.post(endpoint, json={"confirm": True}).status_code == 500
        assert len(list(legacy.parent.iterdir())) == 1
        assert _snapshot(legacy) == saved
        assert client.get(endpoint).json["data"]["can_recover"]
    assert legacy_recovery.copy2 is real_copy

    def recover():
        return app.test_client().post(endpoint, json={"confirm": True})

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _: recover(), range(2)))
    assert sorted(response.status_code for response in responses) == [200, 201]
    copy_id = responses[0].json["data"]["project_id"]
    assert responses[1].json["data"]["project_id"] == copy_id
    assert copy_id != "proj_legacy"
    copy = client.get(f"/api/graph/project/{copy_id}").json["data"]
    assert copy["graph_provider"] == "graphiti"
    assert copy["status"] == "ontology_generated"
    assert copy["recovered_from_project_id"] == "proj_legacy"
    assert not copy["legacy_recovery"]
    assert all(copy[field] is None for field in (
        "graph_id", "graph_build_task_id", "zep_batch_id", "zep_batch_operation_id",
    ))
    directory = legacy.parent / copy_id
    with ZipFile(directory / "legacy-backup.zip") as backup:
        assert {name: backup.read(name) for name in backup.namelist()} == saved
    assert (directory / "extracted_text.txt").read_bytes() == saved["extracted_text.txt"]
    assert client.delete(f"{endpoint}/proj_legacy").status_code == 404
    assert client.delete(f"{endpoint}/{copy_id}").status_code == 200
    assert not directory.exists()
    assert _snapshot(legacy) == saved
    fresh = recover()
    assert fresh.status_code == 201
    assert fresh.json["data"]["project_id"] != copy_id


@pytest.mark.parametrize("separate_markdown", [False, True])
def test_no_source_saved_report_and_new_local_project(app, tmp_path, separate_markdown):
    original = _legacy(tmp_path, "proj_without_source")
    simulation = tmp_path / "simulations" / "sim_saved"
    simulation.mkdir(parents=True)
    (simulation / "state.json").write_text(json.dumps({
        "project_id": "proj_without_source", "graph_id": "zep-fixture-proj_without_source",
    }), encoding="utf-8")
    reports = tmp_path / "reports"
    reports.mkdir()
    text = "# Stored fixture report\n\n<script>untouched Markdown</script>"
    metadata = {
        "report_id": "report_saved", "simulation_id": "sim_saved",
        "graph_id": "zep-fixture-proj_without_source", "status": "completed",
        "simulation_requirement": "Discuss the original source.",
        "created_at": "2025-01-01",
    }
    if separate_markdown:
        (reports / "report_saved.md").write_text(text, encoding="utf-8")
    else:
        metadata["markdown_content"] = text
    (reports / "report_saved.json").write_text(json.dumps(metadata), encoding="utf-8")
    (reports / "report_broken.json").write_text("{invalid json", encoding="utf-8")
    local = _legacy(tmp_path, "proj_local", graph_provider="graphiti", graph_id="local_fixture")
    client = app.test_client()
    endpoint = _endpoint("proj_without_source")
    before = [_snapshot(path) for path in (original, local, simulation, reports)]

    assert client.get("/api/graph/project/legacy").json["data"] == [
        {"project_id": "proj_without_source", "name": "Saved project"},
    ]
    assert client.get("/api/graph/project/proj_without_source").json["data"]["legacy_recovery"]
    assert not client.get("/api/graph/project/proj_local").json["data"]["legacy_recovery"]
    assert client.get(_endpoint("proj_local")).status_code == 409
    details = client.get(endpoint).json["data"]
    assert details["source"] is None
    assert not details["can_recover"]
    assert details["simulation_count"] == 1
    assert details["reports"] == [{"report_id": "report_saved", "created_at": "2025-01-01", "title": None}]
    assert client.post(endpoint, json={"confirm": True}).status_code == 409
    history = client.get("/api/simulation/history").json["data"]
    assert [(item["simulation_id"], item["report_id"]) for item in history] == [("sim_saved", "report_saved")]
    report = client.get("/api/report/report_saved").json["data"]
    assert report["saved_markdown_only"]
    assert report["markdown_content"] == text
    assert [_snapshot(path) for path in (original, local, simulation, reports)] == before


def test_recovery_can_extract_retained_uploads_without_cloud_metadata(app, tmp_path):
    original = _legacy(tmp_path, "proj_batch_only", graph_id=None, zep_batch_id="batch-only")
    (original / "files").mkdir()
    (original / "files" / "source.txt").write_text("Synthetic retained upload.", encoding="utf-8")
    endpoint = _endpoint("proj_batch_only")
    client = app.test_client()
    assert client.get(endpoint).json["data"]["source"] == "uploads"
    response = client.post(endpoint, json={"confirm": True})
    assert response.status_code == 201
    copy_id = response.json["data"]["project_id"]
    assert "Synthetic retained upload." in ProjectManager.get_extracted_text(copy_id)


@pytest.mark.parametrize("status", ["generating", "completed"])
def test_modern_reports_keep_replay_and_history_link(app, tmp_path, status):
    _legacy(tmp_path, "proj_modern", graph_provider="graphiti", graph_id="local_report_graph")
    simulation = tmp_path / "simulations" / "sim_modern"
    simulation.mkdir(parents=True)
    (simulation / "state.json").write_text(json.dumps({
        "project_id": "proj_modern", "graph_id": "local_report_graph",
    }), encoding="utf-8")
    report = tmp_path / "reports" / "report_modern"
    report.mkdir(parents=True)
    (report / "meta.json").write_text(json.dumps({
        "report_id": report.name, "simulation_id": simulation.name, "graph_id": "local_report_graph",
        "status": status, "simulation_requirement": "Discuss the original source.",
        "markdown_content": "# Stored partial or completed report",
    }), encoding="utf-8")
    if status == "completed":
        (report / "agent_log.jsonl").write_text(json.dumps({
            "action": "planning_complete", "details": {"outline": {"title": "Replay", "sections": []}},
        }) + "\n", encoding="utf-8")

    client = app.test_client()
    assert client.get("/api/simulation/history").json["data"][0]["report_id"] == "report_modern"
    details = client.get("/api/report/report_modern").json["data"]
    assert details["status"] == status
    assert not details["saved_markdown_only"]
