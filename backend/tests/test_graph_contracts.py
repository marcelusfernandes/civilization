import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from flask import Flask

from app.api import graph as graph_api
from app.models.project import ProjectManager, ProjectStatus
from app.services.graph_builder import GraphBuilderService
from app.services.text_processor import TextProcessor
from app.services.zep_entity_reader import ZepEntityReader
from app.services.zep_tools import ZepToolsService


@pytest.fixture
def contract():
    path = Path(__file__).parent / "fixtures" / "graph_contracts.json"
    return json.loads(path.read_text(encoding="utf-8"))


def _raw_pages(graphs, field):
    def fetch(graph_id, *, limit, cursor=None):
        rows = graphs[graph_id][field]
        # Introduce a short first page so completeness depends on the cursor.
        if cursor is None:
            page = rows[:1]
            headers = {"Zep-Next-Cursor": "second-page"} if len(rows) > 1 else {}
        else:
            assert cursor == "second-page"
            page = rows[1:]
            headers = {}
        return SimpleNamespace(
            data=[
                SimpleNamespace(**row, uuid_=row["uuid"])
                for row in page
            ],
            headers=headers,
        )

    return SimpleNamespace(
        with_raw_response=SimpleNamespace(get_by_graph_id=fetch)
    )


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
    client = SimpleNamespace(
        graph=SimpleNamespace(
            node=_raw_pages(graphs, "nodes"),
            edge=_raw_pages(graphs, "edges"),
        )
    )
    builder = object.__new__(GraphBuilderService)
    reader = object.__new__(ZepEntityReader)
    tools = object.__new__(ZepToolsService)
    builder.client = reader.client = tools.client = client
    return builder, reader, tools


@pytest.fixture
def graph_http(monkeypatch, tmp_path):
    monkeypatch.setattr(ProjectManager, "PROJECTS_DIR", str(tmp_path))
    # Satisfy the legacy route guard. Each test replaces the provider boundary.
    monkeypatch.setattr(graph_api.Config, "ZEP_API_KEY", "fixture-key")
    app = Flask(__name__)
    app.register_blueprint(graph_api.graph_bp, url_prefix="/api/graph")
    return app.test_client()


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

    operation_id = GraphBuilderService.build_operation_id(first["graph_id"], chunks)
    assert operation_id == GraphBuilderService.build_operation_id(first["graph_id"], list(chunks))
    assert operation_id != GraphBuilderService.build_operation_id(second["graph_id"], chunks)
    assert operation_id != GraphBuilderService.build_operation_id(first["graph_id"], chunks[::-1])


def test_ontology_and_ordered_chunks_reach_the_graph(contract):
    ontology_calls = []
    submissions = []

    def add_items(*, items, **kwargs):
        submissions.extend((item.graph_id, item.data) for item in items)
        return [
            SimpleNamespace(episode_uuid=f"chunk-{index}")
            for index, _ in enumerate(items)
        ]

    builder = object.__new__(GraphBuilderService)
    builder.client = SimpleNamespace(
        graph=SimpleNamespace(set_ontology=lambda **schema: ontology_calls.append(schema)),
        batch=SimpleNamespace(
            create=lambda **kwargs: SimpleNamespace(batch_id="fixture-batch"),
            add=add_items,
            process=lambda **kwargs: SimpleNamespace(status="queued"),
        ),
    )

    graph_id = contract["graph"]["graph_id"]
    chunks = contract["document"]["chunks"]
    builder.set_ontology(graph_id, contract["ontology"])
    submission = builder.add_text_batches(graph_id, chunks)

    [schema] = ontology_calls
    assert schema["graph_ids"] == [graph_id]
    assert {
        name: set(model.model_fields) for name, model in schema["entities"].items()
    } == {"Person": {"role"}, "Organization": {"sector"}}
    edge_model, endpoints = schema["edges"]["WORKS_AT"]
    assert set(edge_model.model_fields) == {"basis"}
    assert [(pair.source, pair.target) for pair in endpoints] == [("Person", "Organization")]
    assert submissions == [(graph_id, chunk) for chunk in chunks]
    assert submission.item_count == len(chunks)


def test_graph_api_preserves_all_pages_and_an_empty_graph(
    contract, graph_services, graph_http, monkeypatch
):
    builder, _, _ = graph_services
    monkeypatch.setattr(graph_api, "GraphBuilderService", lambda **kwargs: builder)

    for expected in (contract["graph"], contract["empty_graph"]):
        response = graph_http.get(f'/api/graph/data/{expected["graph_id"]}')
        assert response.status_code == 200
        assert response.get_json() == {"success": True, "data": expected}


def test_similar_projects_keep_separate_graph_ids_and_records(contract, graph_services):
    builder, _, _ = graph_services
    first, second = contract["projects"]
    first_graph = builder.get_graph_data(first["graph_id"])
    second_graph = builder.get_graph_data(second["graph_id"])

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
    _, reader, _ = graph_services
    graph_id = contract["graph"]["graph_id"]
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


def test_report_evidence_keeps_fact_identity_and_temporal_state(contract, graph_services):
    _, _, tools = graph_services
    graph = contract["graph"]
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


def test_interrupted_build_remains_addressable_and_reports_recovery(
    contract, graph_http, tmp_path, monkeypatch
):
    interrupted = contract["interrupted_project"]
    _write_project(tmp_path, interrupted)
    monkeypatch.setattr(
        graph_api,
        "TaskManager",
        lambda: SimpleNamespace(get_task=lambda _task_id: None),
    )

    def unexpected_builder(**kwargs):
        pytest.fail("An interrupted build without a checkpoint must not start ingestion")

    monkeypatch.setattr(graph_api, "GraphBuilderService", unexpected_builder)
    response = graph_http.post(
        "/api/graph/build", json={"project_id": interrupted["project_id"]}
    )
    assert response.status_code == 409
    body = response.get_json()
    assert body["success"] is False
    assert body["recoverable"] is True
    assert body["task_id"] == interrupted["graph_build_task_id"]

    saved = ProjectManager.get_project(interrupted["project_id"])
    assert saved.status == ProjectStatus.FAILED
    assert saved.graph_id == interrupted["graph_id"]
    assert saved.error == body["error"]
