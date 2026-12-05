import json
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

import pytest
from flask import Flask

from app.api import graph as graph_api
from app.models.project import ProjectManager, ProjectStatus
from app.services.graph.client import GraphServiceError
from app.services.graph.entity_reader import GraphEntityReader
from app.services.graph.lifecycle import build_local_graph
from app.services.graph.reads import ProjectGraphReads
from app.services import graphiti_report_tools
from app.services.graphiti_report_tools import GraphitiReportTools
from app.services.text_processor import TextProcessor


@pytest.fixture
def contract():
    path = Path(__file__).parent / "fixtures" / "graph_contracts.json"
    return json.loads(path.read_text(encoding="utf-8"))


class FixtureGraph:
    def __init__(self, graph_id, data):
        self.graph_id = graph_id
        self.data = data
        self.writes = []

    def ingest(self, operation, payload):
        self.writes.append((operation, payload))
        if operation == "initialize":
            return {"ingestion_id": "manifest", "completed_count": 0}
        assert operation == "append"
        return {"completed_count": payload["index"] + 1}

    def read(self, operation, payload):
        if operation == "list_nodes":
            key, rows = "nodes", self.data["nodes"]
        else:
            assert operation == "list_edges"
            key = "edges"
            rows = [dict(row, source_node_name=None, target_node_name=None) for row in self.data[key]]
        # A short first page must not hide any later rows.
        if payload["cursor"] is None:
            return {key: rows[:1], "next_cursor": "second-page" if len(rows) > 1 else None}
        assert payload["cursor"] == "second-page"
        return {key: rows[1:], "next_cursor": None}


@pytest.fixture
def graph_services(contract):
    first, second = contract["projects"]
    graph = contract["graph"]
    graphs = {
        first["graph_id"]: graph,
        second["graph_id"]: {
            "nodes": [
                dict(graph["nodes"][0], uuid="lumen-2-mira", summary="Mira builds gliders."),
                dict(graph["nodes"][1], uuid="lumen-2-org", summary="Lumen builds gliders."),
            ],
            "edges": [
                dict(
                    graph["edges"][0],
                    uuid="lumen-2-employment",
                    source_node_uuid="lumen-2-mira",
                    target_node_uuid="lumen-2-org",
                    episodes=["lumen-2-chunk-0"],
                )
            ],
        },
        contract["empty_graph"]["graph_id"]: contract["empty_graph"],
    }
    return {graph_id: FixtureGraph(graph_id, data) for graph_id, data in graphs.items()}


@pytest.fixture
def graph_http(monkeypatch, tmp_path):
    monkeypatch.setattr(ProjectManager, "PROJECTS_DIR", str(tmp_path))
    app = Flask(__name__)
    app.register_blueprint(graph_api.graph_bp, url_prefix="/api/graph")
    return app.test_client()


@pytest.mark.parametrize("locale", [None, "en", "zh", "zh-CN", "unsupported", "es", "zh-CN,zh;q=0.9"])
def test_graph_inspector_explains_unavailable_runtime(
    contract, graph_http, tmp_path, monkeypatch, locale
):
    project = contract["projects"][0]
    _write_project(tmp_path, project)

    def unavailable(_graph_id):
        raise GraphServiceError("Unavailable", code="graph_unavailable")

    monkeypatch.setattr(graph_api, "_local_graph_client", unavailable)
    headers = {"Accept-Language": locale} if locale is not None else {}
    response = graph_http.get(f'/api/graph/data/{project["graph_id"]}', headers=headers)

    assert response.status_code == 503
    assert response.json["code"] == "graph_unavailable"
    assert response.json["error"].startswith("The private graph service or Neo4j is unavailable.")


def test_document_chunks_and_ingestion_identity(contract):
    document = contract["document"]
    chunks = TextProcessor.split_text(
        document["text"], document["chunk_size"], document["chunk_overlap"]
    )
    assert chunks == document["chunks"]

    first, second = contract["projects"]
    second_chunks = TextProcessor.split_text(
        second["text"], document["chunk_size"], document["chunk_overlap"]
    )
    assert first["text"] == document["text"]
    assert second_chunks[0] == chunks[0]
    assert second_chunks != chunks


def test_ontology_and_ordered_chunks_reach_the_graph(contract, graph_services):
    graph_id = contract["graph"]["graph_id"]
    client = graph_services[graph_id]
    chunks = contract["document"]["chunks"]
    progress = []
    result = build_local_graph(
        client, contract["ontology"], chunks, project_id=contract["projects"][0]["project_id"],
        on_progress=lambda *args: progress.append(args),
    )

    (operation, manifest), *appends = client.writes
    assert operation == "initialize"
    assert manifest["ontology"] == contract["ontology"]
    assert manifest["source_description"] == "Civilization project proj-lumen"
    assert manifest["chunk_digests"] == [sha256(chunk.encode()).hexdigest() for chunk in chunks]
    assert appends == [
        ("append", {"ingestion_id": "manifest", "index": index, "text": chunk})
        for index, chunk in enumerate(chunks)
    ]
    assert progress == [(0, 2), (1, 2), (2, 2)]
    assert result == contract["graph"]


def test_graph_api_preserves_all_pages_and_an_empty_graph(
    contract, graph_services, graph_http, monkeypatch, tmp_path
):
    monkeypatch.setattr(graph_api, "_local_graph_client", graph_services.__getitem__)

    for index, expected in enumerate((contract["graph"], contract["empty_graph"])):
        _write_project(tmp_path, dict(
            contract["prior_project"], project_id=f"proj-contract-{index}", graph_id=expected["graph_id"],
        ))
        response = graph_http.get(f'/api/graph/data/{expected["graph_id"]}')
        assert response.status_code == 200
        assert response.get_json() == {"success": True, "data": expected}


def test_similar_projects_keep_separate_graph_ids_and_records(contract, graph_services):
    first, second = contract["projects"]
    first_graph = ProjectGraphReads(graph_services[first["graph_id"]]).graph_data()
    second_graph = ProjectGraphReads(graph_services[second["graph_id"]]).graph_data()

    assert first_graph["graph_id"] == first["graph_id"]
    assert second_graph["graph_id"] == second["graph_id"]
    assert [node["name"] for node in second_graph["nodes"]] == ["Mira", "Lumen"]
    assert [node["uuid"] for node in second_graph["nodes"]] == ["lumen-2-mira", "lumen-2-org"]
    assert [edge["uuid"] for edge in second_graph["edges"]] == ["lumen-2-employment"]
    assert second_graph["edges"][0]["episodes"] == ["lumen-2-chunk-0"]
    assert first_graph == contract["graph"]


def test_simulation_gets_custom_types_attributes_and_both_edge_directions(
    contract, graph_services
):
    graph_id = contract["graph"]["graph_id"]
    reader = GraphEntityReader(ProjectGraphReads(graph_services[graph_id]))
    types = [entity["name"] for entity in contract["ontology"]["entity_types"]]
    result = reader.filter_defined_entities(graph_id, types).to_dict()
    assert set(result["entity_types"]) == set(types)
    assert result["total_count"] == 3
    assert result["filtered_count"] == 2

    entities = {entity["uuid"]: entity for entity in result["entities"]}
    assert set(entities) == {"lumen-mira", "lumen-org"}
    mira = entities["lumen-mira"]
    assert mira["labels"] == ["Entity", "Person"]
    assert mira["summary"] == "Mira repairs aircraft."
    assert mira["attributes"] == {"role": "mechanic"}

    organization = entities["lumen-org"]
    assert organization["attributes"] == {"sector": "aviation"}
    assert organization["related_edges"] == [
        {
            "direction": "incoming",
            "edge_name": "WORKS_AT",
            "fact": "Mira works at Lumen.",
            "source_node_uuid": "lumen-mira",
        },
        {
            "direction": "outgoing",
            "edge_name": "BUILDS",
            "fact": "Lumen builds a kite.",
            "target_node_uuid": "lumen-kite",
        },
    ]
    assert {node["uuid"] for node in organization["related_nodes"]} == {
        "lumen-mira", "lumen-kite"
    }

    limited = reader.filter_defined_entities(
        graph_id, ["Person"], enrich_with_edges=False
    ).to_dict()
    assert limited["entities"] == [dict(mira, related_edges=[], related_nodes=[])]


def test_report_evidence_keeps_fact_identity_and_temporal_state(contract, graph_services, monkeypatch):
    monkeypatch.setattr(graphiti_report_tools, "datetime", SimpleNamespace(
        fromisoformat=datetime.fromisoformat,
        now=lambda tz: datetime(2027, 1, 1, tzinfo=timezone.utc),
    ))
    graph = contract["graph"]
    tools = GraphitiReportTools(ProjectGraphReads(graph_services[graph["graph_id"]]))
    first, second = tools.get_all_edges(graph["graph_id"])
    fields = (
        "uuid", "name", "fact", "source_node_uuid", "target_node_uuid",
        "created_at", "valid_at", "invalid_at", "expired_at",
    )
    for evidence, expected in zip((first, second), graph["edges"], strict=True):
        assert evidence.to_dict() == {
            **{field: expected[field] for field in fields},
            "source_node_name": None,
            "target_node_name": None,
            **{field: expected[field] for field in ("attributes", "episodes", "fact_type")},
            "evidence_status": "invalidated" if evidence is first else "current",
        }
    assert first.is_invalid and first.is_expired
    assert not second.is_invalid and not second.is_expired


def _write_project(root, data):
    directory = root / data["project_id"]
    directory.mkdir()
    (directory / "project.json").write_text(json.dumps(data), encoding="utf-8")


def test_prior_project_file_keeps_identity_and_default_values(
    contract, graph_http, tmp_path
):
    prior = contract["prior_project"]
    _write_project(tmp_path, prior)
    project = ProjectManager.get_project(prior["project_id"])
    assert project.status == ProjectStatus.GRAPH_COMPLETED
    ProjectManager.save_project(project)
    response = graph_http.get(f'/api/graph/project/{prior["project_id"]}')
    assert response.status_code == 200
    saved = response.get_json()["data"]
    assert {key: saved[key] for key in prior if key != "updated_at"} == {
        key: value for key, value in prior.items() if key != "updated_at"
    }
    assert saved["chunk_size"] == 500
    assert saved["chunk_overlap"] == 50
    assert saved["zep_batch_id"] is None
    assert saved["zep_batch_operation_id"] is None


def test_interrupted_legacy_build_rejects_replay_and_preserves_metadata(
    contract, graph_http, tmp_path, monkeypatch
):
    interrupted = contract["interrupted_project"]
    _write_project(tmp_path, interrupted)

    def unexpected_graph_client(graph_id):
        pytest.fail("A legacy graph must be recovered explicitly")

    monkeypatch.setattr(graph_api, "_local_graph_client", unexpected_graph_client)
    response = graph_http.post("/api/graph/build", json={"project_id": interrupted["project_id"]})
    assert response.status_code == 409
    assert response.get_json()["code"] == "legacy_recovery_required"

    saved = ProjectManager.get_project(interrupted["project_id"])
    assert saved.status == ProjectStatus.GRAPH_BUILDING
    assert saved.graph_id == interrupted["graph_id"]
    assert saved.graph_build_task_id == interrupted["graph_build_task_id"]
