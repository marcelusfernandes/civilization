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


@pytest.fixture
def app(tmp_path, monkeypatch):
    for model, attr, directory in (
        (ProjectManager, "PROJECTS_DIR", "projects"),
        (SimulationManager, "SIMULATION_DATA_DIR", "simulations"),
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


def test_no_source_saved_report_and_new_local_project(app, tmp_path):
    original = _legacy(tmp_path, "proj_without_source")
    simulation = tmp_path / "simulations" / "sim_saved"
    simulation.mkdir(parents=True)
    (simulation / "state.json").write_text(json.dumps({
        "project_id": "proj_without_source", "graph_id": "zep-fixture-proj_without_source",
    }), encoding="utf-8")
    reports = tmp_path / "reports"
    reports.mkdir()
    (reports / "report_saved.json").write_text(json.dumps({
        "report_id": "report_saved", "simulation_id": "sim_saved",
        "graph_id": "zep-fixture-proj_without_source", "status": "completed",
        "simulation_requirement": "Discuss the original source.",
        "created_at": "2025-01-01",
    }), encoding="utf-8")
    (reports / "report_saved.md").write_text("# Stored fixture report", encoding="utf-8")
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
    assert client.get("/api/report/report_saved").json["data"]["markdown_content"] == "# Stored fixture report"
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
