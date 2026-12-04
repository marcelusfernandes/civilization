"""Exercise the HTTP ingestion protocol against disposable Neo4j."""

from asyncio import Barrier, gather
from dataclasses import replace
from hashlib import sha256
import os
from uuid import uuid4

import pytest
from graphiti_core.embedder.client import EmbedderClient
from graphiti_core.llm_client.client import LLMClient
from starlette.testclient import TestClient

from civilization_graph import ingestion
from civilization_graph.runtime import GraphRuntime, create_graph
from civilization_graph.server import create_app

PERSON = "Ada Example"
ORG = "Synthetic Observatory"
TEXT = f"{PERSON} collaborates with the {ORG}."
SOURCE = "synthetic-collaboration.txt"
SOURCE_TIME = "2025-02-03T12:30:00+00:00"
VALID_FROM = "2020-02-03T00:00:00+00:00"
VALID_TO = "2024-01-01T00:00:00+00:00"
SECRET = "synthetic-provider-error-body"
ONTOLOGY = {
    "entity_types": [
        {"name": "Person", "description": "Individual", "attributes": [{"name": "role"}]},
        {"name": "Organization", "description": "Organization", "attributes": [{"name": "sector"}]},
    ],
    "edge_types": [{
        "name": "COLLABORATES_WITH",
        "source_targets": [{"source": "Person", "target": "Organization"}],
        "attributes": [{"name": "capacity", "type": "text"}],
    }],
}


class ExtractionClient(LLMClient):
    def __init__(self):
        super().__init__(None)
        self.fail = False
        self.reverse = False
        self.extractions = 0

    async def _generate_response(self, messages, response_model, *args, **kwargs):
        kind = response_model.__name__
        if kind == "ExtractedEntities":
            self.extractions += 1
            if self.fail:
                raise RuntimeError(SECRET)

        dates = {"valid_at": VALID_FROM, "invalid_at": VALID_TO}
        entities = [
            {"name": PERSON, "entity_type_id": 1},
            {"name": ORG, "entity_type_id": 2},
        ]
        source, target = (ORG, PERSON) if self.reverse else (PERSON, ORG)
        edge = {
            "source_entity_name": source,
            "target_entity_name": target,
            "relation_type": "COLLABORATES_WITH",
            "fact": TEXT,
            **dates,
        }
        responses = {
            "ExtractedEntities": {"extracted_entities": entities},
            "ExtractedEdges": {"edges": [edge]},
            "EdgeTimestamps": dates,
            "BatchEdgeTimestamps": {"timestamps": [dates]},
            "Person": {"role": "mathematician"},
            "Organization": {"sector": "science"},
            "COLLABORATES_WITH": {"capacity": "research"},
            "SummarizedEntities": {"summaries": [{"name": name, "summary": TEXT} for name in (PERSON, ORG)]},
            "EntitySummary": {"summary": TEXT},
            "EdgeDuplicate": {"duplicate_facts": [], "contradicted_facts": []},
            "NodeResolutions": {"entity_resolutions": []},
        }
        return response_model.model_validate(responses[kind]).model_dump()


class FixedEmbedder(EmbedderClient):
    async def create(self, input_data):
        return [1.0] + [0.0] * 1023

    async def create_batch(self, input_data_list):
        return [await self.create(value) for value in input_data_list]


@pytest.fixture
def real_runtime(settings):
    uri = os.environ.get("GRAPH_TEST_NEO4J_URI")
    if not uri:
        pytest.skip("Supply a disposable Neo4j database")
    database = replace(settings.database, uri=uri, password=os.environ["GRAPH_TEST_NEO4J_PASSWORD"])
    settings = replace(settings, database=database)
    llm = ExtractionClient()

    def factory(settings, resources):
        graph = create_graph(settings, resources)
        graph.clients.llm_client = llm
        graph.clients.embedder = FixedEmbedder()
        return graph

    return settings, factory, llm


def manifest(*chunks):
    return {
        "ontology": ONTOLOGY,
        "source_description": SOURCE,
        "reference_time": SOURCE_TIME,
        "chunk_digests": [sha256(chunk.encode()).hexdigest() for chunk in chunks],
    }


@pytest.mark.neo4j
def test_typed_ingestion_recovers_from_failure_and_ambiguous_commit(real_runtime, monkeypatch, caplog):
    settings, factory, llm = real_runtime
    runtime = GraphRuntime(settings, factory)
    graph_id = f"document/{uuid4()}"
    chunks = [TEXT, f"More information: {TEXT}"]
    request = manifest(*chunks)
    fail_after_commit = True

    async def lose_reply_once(project, payload):
        nonlocal fail_after_commit
        result = await ingestion.append(project, payload)
        if fail_after_commit:
            fail_after_commit = False
            raise TimeoutError
        return result

    monkeypatch.setitem(ingestion.OPERATIONS, "append", lose_reply_once)

    def post(client, operation, payload):
        return client.post(
            f"/v1/ingestion/{operation}",
            headers={"Authorization": f"Bearer {settings.token}"},
            json={"graph_id": graph_id, "payload": payload},
        )

    with TestClient(create_app(settings, runtime)) as client:
        invalid = {"entity_types": [], "edge_types": ONTOLOGY["edge_types"]}
        assert post(client, "initialize", dict(request, ontology=invalid)).json() == {
            "error": "unsupported_ontology",
        }
        assert post(client, "status", {}).status_code == 404
        initial = post(client, "initialize", request).json()
        first = {"ingestion_id": initial["ingestion_id"], "index": 0, "text": chunks[0]}
        second = dict(first, index=1, text=chunks[1])
        assert initial["episode_count"] == 2 and initial["completed_count"] == 0
        assert post(client, "append", dict(first, text="  ")).status_code == 400
        assert post(client, "append", dict(first, text="changed text")).status_code == 409
        assert post(client, "append", second).json() == {"error": "chunk_out_of_order"}

        llm.fail = True
        assert post(client, "append", first).json() == {"error": "graph_operation_failed"}
        llm.fail = False
        llm.reverse = True
        assert post(client, "append", first).json() == {"error": "extracted_edge_outside_ontology"}
        llm.reverse = False
        assert post(client, "status", {}).json()["completed_count"] == 0

        result = post(client, "append", first)
        assert result.status_code == 504 and result.json() == {"error": "graph_timeout"}

    # TestClient closes the Graphiti runtime and its Neo4j driver, then creates
    # a fresh driver on another event loop when the next client starts.
    with TestClient(create_app(settings, runtime)) as client:
        checkpoint = post(client, "initialize", dict(request, reference_time="2030-01-01T00:00:00Z")).json()
        assert checkpoint["ingestion_id"] == initial["ingestion_id"]
        assert checkpoint["completed_count"] == 1
        assert checkpoint["reference_time"] == SOURCE_TIME
        assert post(client, "initialize", manifest(*reversed(chunks))).status_code == 409

        calls = llm.extractions
        replay = post(client, "append", first).json()
        assert llm.extractions == calls
        committed = post(client, "append", second).json()
        assert committed["complete"] and committed["completed_count"] == 2
        assert replay["episode_uuid"] != committed["episode_uuid"]
        project = runtime.for_project(graph_id)

        async def verify():
            episodes, _, _ = await project.graph.driver.execute_query(
                "MATCH (e:Episodic {group_id: $group}) "
                "RETURN e.uuid AS uuid, e.content AS content, e.source_description AS description, "
                "e.source AS source, e.valid_at AS event_time, e.created_at AS created_at",
                group=project.group_id,
            )
            assert len(episodes) == len(chunks)
            assert {row["uuid"] for row in episodes} == {replay["episode_uuid"], committed["episode_uuid"]}
            assert {row["content"] for row in episodes} == set(chunks)
            assert all(row["description"] == SOURCE and row["source"] == "text" for row in episodes)
            assert all(row["event_time"].to_native().isoformat() == SOURCE_TIME for row in episodes)
            assert all(row["created_at"] > row["event_time"] for row in episodes)

            facts, _, _ = await project.graph.driver.execute_query(
                "MATCH (p:Person)-[r:RELATES_TO]->(o:Organization) "
                "WHERE p.group_id = $group AND r.group_id = $group AND o.group_id = $group "
                "RETURN p.name AS person, o.name AS organization, p.role AS role, o.sector AS sector, "
                "r.name AS type, r.capacity AS capacity, r.episodes AS episodes, "
                "r.valid_at AS valid_from, r.invalid_at AS valid_to, r.created_at AS created_at",
                group=project.group_id,
            )
            assert facts
            fact = next(row for row in facts if replay["episode_uuid"] in row["episodes"])
            assert (fact["person"], fact["organization"], fact["role"], fact["sector"]) == (
                PERSON, ORG, "mathematician", "science",
            )
            assert (fact["type"], fact["capacity"]) == ("COLLABORATES_WITH", "research")
            assert fact["valid_from"].to_native().isoformat() == VALID_FROM
            assert fact["valid_to"].to_native().isoformat() == VALID_TO
            assert fact["created_at"] > fact["valid_to"]

        client.portal.call(verify)

    assert SECRET not in caplog.text
    assert TEXT not in caplog.text


@pytest.mark.neo4j
@pytest.mark.asyncio
async def test_concurrent_document_retries_commit_one_episode(real_runtime, monkeypatch):
    settings, factory, _ = real_runtime
    runtime = GraphRuntime(settings, factory)
    retry_runtime = GraphRuntime(settings, factory)
    await runtime.start()
    try:
        await retry_runtime.start()
        graph_id = f"concurrent/{uuid4()}"
        project = runtime.for_project(graph_id)
        retry_project = retry_runtime.for_project(graph_id)
        barrier = Barrier(2)

        def synchronize_writes(graph):
            original = graph._process_episode_data

            async def write(*args, **kwargs):
                await barrier.wait()
                return await original(*args, **kwargs)

            monkeypatch.setattr(graph, "_process_episode_data", write)

        synchronize_writes(project.graph)
        synchronize_writes(retry_project.graph)
        checkpoint = await ingestion.initialize(project, manifest(TEXT))
        data = {"ingestion_id": checkpoint["ingestion_id"], "index": 0, "text": TEXT}
        results = await gather(ingestion.append(project, data), ingestion.append(retry_project, data))
        assert results[0] == results[1]
        rows, _, _ = await project.graph.driver.execute_query(
            "MATCH (e:Episodic {group_id: $group}) RETURN count(e) AS count",
            group=project.group_id,
        )
        assert rows[0]["count"] == 1 and results[0]["completed_count"] == 1
    finally:
        await retry_runtime.close()
        await runtime.close()



@pytest.mark.neo4j
def test_activity_episode_survives_lost_reply_and_runtime_restart(real_runtime, monkeypatch):
    settings, factory, llm = real_runtime
    runtime = GraphRuntime(settings, factory)
    graph_id, other_graph_id = (f"activity/{uuid4()}" for _ in range(2))
    document = manifest(TEXT)
    action = {
        "activity_id": uuid4().hex,
        "simulation_id": "sim_synthetic",
        "run_id": uuid4().hex,
        "platform": "twitter",
        "text": f"Activity: {TEXT}",
        "reference_time": "2025-02-04T11:35:01-03:00",
    }
    lost_reply = False

    async def lose_first_activity_reply(project, payload):
        nonlocal lost_reply
        result = await ingestion.append_activity(project, payload)
        if not lost_reply:
            lost_reply = True
            raise TimeoutError
        return result

    monkeypatch.setitem(ingestion.OPERATIONS, "append_activity", lose_first_activity_reply)

    def post(client, operation, payload, scope=graph_id):
        return client.post(
            f"/v1/ingestion/{operation}",
            headers={"Authorization": f"Bearer {settings.token}"},
            json={"graph_id": scope, "payload": payload},
        )

    with TestClient(create_app(settings, runtime)) as client:
        assert post(client, "append_activity", action).status_code == 404
        initial = post(client, "initialize", document).json()
        assert post(client, "append_activity", action).json() == {"error": "document_ingestion_incomplete"}
        committed = post(client, "append", {
            "ingestion_id": initial["ingestion_id"], "index": 0, "text": TEXT,
        }).json()
        assert post(client, "append_activity", action).status_code == 504

    with TestClient(create_app(settings, runtime)) as client:
        calls = llm.extractions
        first = post(client, "append_activity", action).json()["episode_uuid"]
        assert llm.extractions == calls
        assert post(client, "append_activity", dict(action, text="Different activity")).status_code == 409
        second = post(client, "append_activity", dict(
            action, activity_id=uuid4().hex, platform="reddit", simulation_id="sim_other",
        )).json()["episode_uuid"]
        assert first != second
        scope = {"simulation_id": action["simulation_id"], "run_id": None}
        status = post(client, "activity_status", scope).json()
        assert status["run_id"] == action["run_id"]
        assert list(status["receipts"]) == [first]
        assert len(status["receipts"][first]) == 64
        assert post(client, "activity_status", dict(scope, run_id=action["run_id"])).json() == status
        assert post(client, "activity_status", dict(scope, run_id=uuid4().hex)).json()["receipts"] == {}
        assert post(client, "activity_status", dict(scope, simulation_id="missing")).status_code == 409
        assert post(client, "status", {}).json() == {
            key: value for key, value in committed.items() if key != "episode_uuid"
        }

        other_initial = post(client, "initialize", manifest(), other_graph_id)
        assert other_initial.status_code == 200
        other = post(client, "append_activity", action, other_graph_id).json()["episode_uuid"]
        assert other not in {first, second}

        async def verify():
            project = runtime.for_project(graph_id)
            rows, _, _ = await project.graph.driver.execute_query(
                "MATCH (e:Episodic {group_id: $group}) "
                "WHERE e.activity_digest IS NOT NULL "
                "RETURN e.uuid AS uuid, e.content AS content, "
                "e.source_description AS description, e.valid_at AS event_time",
                group=project.group_id,
            )
            by_uuid = {row["uuid"]: row for row in rows}
            assert len(rows) == len(by_uuid) == 2
            assert set(by_uuid) == {first, second}
            assert by_uuid[first]["description"].endswith("on twitter")
            assert by_uuid[second]["description"].endswith("on reddit")
            for row in rows:
                assert row["content"] == action["text"]
                assert row["event_time"].to_native().isoformat() == "2025-02-04T14:35:01+00:00"

        client.portal.call(verify)
