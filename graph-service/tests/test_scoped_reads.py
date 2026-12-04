from dataclasses import replace
from datetime import datetime
import json
import os
from pathlib import Path
from uuid import uuid4

import httpx
from neo4j.exceptions import ServiceUnavailable
import pytest

from civilization_graph.runtime import GraphRuntime
from civilization_graph.server import create_app


CONTRACT = json.loads(
    (Path(__file__).resolve().parents[2] / "backend/tests/fixtures/graph_contracts.json").read_text(encoding="utf-8")
)


@pytest.mark.neo4j
@pytest.mark.asyncio
async def test_common_read_contracts_on_real_neo4j(settings, monkeypatch):
    uri = os.environ.get("GRAPH_TEST_NEO4J_URI")
    if not uri:
        pytest.skip("Supply a disposable Neo4j database")
    database = replace(settings.database, uri=uri, password=os.environ["GRAPH_TEST_NEO4J_PASSWORD"])
    settings = replace(settings, database=database)
    runtime = GraphRuntime(settings)
    suffix = str(uuid4())
    first, other, empty, missing = [f"{key}/{suffix}" for key in ("first", "other", "empty", "missing")]
    await runtime.start()
    project = runtime.for_project(first)

    async def embed_query(input_data):
        assert list(input_data) == ["mechanic employment"]
        return [0.4, 0.3, 0.2, 0.1]

    monkeypatch.setattr(project.graph.clients.embedder, "create", embed_query)
    group = project.group_id
    other_group = runtime.for_project(other).group_id
    empty_group = runtime.for_project(empty).group_id
    driver = project.graph.driver
    app = create_app(settings, runtime)
    try:
        await driver.execute_query("""
            UNWIND $groups AS group_id CREATE (:CivilizationGraph {group_id: group_id, batch_digest: 'test'})
        """, groups=[group, other_group, empty_group])
        source = CONTRACT["graph"]
        for scoped_group, prefix in ((group, ""), (other_group, "other-")):
            for node in source["nodes"]:
                fields = {
                    **node["attributes"], "name": node["name"], "summary": node["summary"],
                    "uuid": prefix + node["uuid"], "name_embedding": [0.4, 0.3, 0.2, 0.1]
                    if node["uuid"] == "lumen-mira" else [-0.4, -0.3, -0.2, -0.1],
                }
                if node["created_at"]:
                    fields["created_at"] = datetime.fromisoformat(node["created_at"])
                await driver.execute_query("""
                    CREATE (n:Entity {group_id: $group}) SET n += $fields
                    SET n:$($labels)
                """, group=scoped_group, fields=fields, labels=[label for label in node["labels"] if label != "Entity"])
            for edge in source["edges"]:
                fields = {
                    **edge["attributes"], "uuid": prefix + edge["uuid"], "name": edge["name"],
                    "fact": edge["fact"], "episodes": [prefix + episode for episode in edge["episodes"]],
                    "fact_embedding": [0.4, 0.3, 0.2, 0.1]
                    if edge["uuid"] == "lumen-employment" else [-0.4, -0.3, -0.2, -0.1],
                }
                if prefix and fields["uuid"].endswith("builds"):
                    fields["fact"] = "Lumen builds a glider."
                for field in ("created_at", "valid_at", "invalid_at", "expired_at"):
                    if edge[field]:
                        fields[field] = datetime.fromisoformat(edge[field])
                await driver.execute_query("""
                    MATCH (a:Entity {group_id: $group, uuid: $start}), (b:Entity {group_id: $group, uuid: $end})
                    CREATE (a)-[e:RELATES_TO {group_id: $group}]->(b)
                    SET e += $fields
                """, group=scoped_group, start=prefix + edge["source_node_uuid"],
                    end=prefix + edge["target_node_uuid"], fields=fields)
        await driver.execute_query("""
            MATCH (a:Entity {group_id: $group, uuid: 'lumen-org'})-[e:RELATES_TO {uuid: 'lumen-builds'}]->(b)
            WITH a, e, b CREATE (a)-[copy:RELATES_TO]->(b) SET copy = properties(e)
            CREATE (episode:Episodic {group_id: $group, uuid: 'lumen-chunk-1'})
            CREATE (episode)-[:MENTIONS {group_id: $group}]->(b)
            CREATE (:Bookkeeping {group_id: $group})
            CREATE (:Entity {group_id: 'unrelated-' + $group, uuid: 'external-' + $group})
        """, group=group)
        await driver.execute_query("""
            MATCH (a:Entity {group_id: $group, uuid: 'lumen-mira'}),
                  (b:Entity {group_id: $other, uuid: 'other-lumen-org'})
            CREATE (a)-[:RELATES_TO {
                group_id: $group, uuid: 'cross-project-fact', name: 'WORKS_AT', fact: 'Mira works at Lumen.',
                created_at: datetime(), episodes: [], fact_embedding: [0.4, 0.3, 0.2, 0.1]
            }]->(b)
        """, group=group, other=other_group)

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test",
            headers={"Authorization": f"Bearer {settings.token}"},
        ) as client:
            async def operation(name, graph_id=first, **payload):
                return await client.post(
                    f"/v1/reads/{name}", json={"graph_id": graph_id, "payload": payload},
                )

            async def success(name, graph_id=first, **payload):
                response = await operation(name, graph_id, **payload)
                assert response.status_code == 200, response.json()
                return response.json()

            async def collect_pages(name, key):
                cursor = None
                items = []
                while True:
                    page = await success(name, limit=1, cursor=cursor)
                    items.extend(page[key])
                    if page["next_cursor"] is None:
                        return items
                    assert page["next_cursor"] != cursor
                    cursor = page["next_cursor"]

            nodes = await collect_pages("list_nodes", "nodes")
            assert len(nodes) == len(source["nodes"])
            assert {node["uuid"]: node for node in nodes} == {node["uuid"]: node for node in source["nodes"]}
            edges = await collect_pages("list_edges", "edges")
            assert len(edges) == len(source["edges"])
            assert {edge["uuid"]: edge for edge in edges} == {
                edge["uuid"]: dict(edge, source_node_name=None, target_node_name=None) for edge in source["edges"]
            }
            assert await success("get_edge", uuid="lumen-employment") == {"edge": source["edges"][0]}
            assert await success("get_node", uuid="lumen-org") == {"node": source["nodes"][1]}
            for name, uuid, error in [
                ("get_node", "other-lumen-org", "node_not_found"),
                ("neighborhood", "other-lumen-org", "node_not_found"),
                ("get_edge", "other-lumen-employment", "edge_not_found"),
                ("get_edge", "cross-project-fact", "edge_not_found"),
            ]:
                response = await operation(name, uuid=uuid, group_id=other_group)
                assert (response.status_code, response.json()) == (404, {"error": error})

            context = await success("neighborhood", uuid="lumen-org", limit=1)
            final = await success("neighborhood", uuid="lumen-org", limit=1, cursor=context["next_cursor"])
            assert final["next_cursor"] is None
            assert {item["uuid"] for item in context["nodes"] + final["nodes"]} == {"lumen-mira", "lumen-kite"}
            assert {edge["source_node_uuid"] for edge in context["edges"] + final["edges"]} == {"lumen-org", "lumen-mira"}
            assert await success("statistics") == {
                "entity_types": {"Person": 1, "Organization": 1}, "relation_types": {"WORKS_AT": 1, "BUILDS": 1},
                "total_nodes": source["node_count"], "total_edges": source["edge_count"],
            }

            first_matches = await success("search", query="Mira works")
            other_matches = await success("search", other, query="Mira works")
            assert [node["uuid"] for node in first_matches["nodes"]] == ["lumen-mira"]
            assert [node["uuid"] for node in other_matches["nodes"]] == ["other-lumen-mira"]
            assert [edge["uuid"] for edge in first_matches["edges"]] == ["lumen-employment"]
            assert [edge["uuid"] for edge in other_matches["edges"]] == ["other-lumen-employment"]
            assert (await success("search", query="glider", scope="edges"))["edges"] == []
            assert (await success("search", query="Mira works", as_of="2026-01-01T00:00:00Z"))["edges"]
            assert (await success("search", query="Mira works", as_of="2026-02-01T00:00:00Z"))["edges"] == []
            assert (await success("search", query="kite", as_of="2024-01-01T00:00:00Z"))["edges"]
            assert (await operation("search", query="Mira works", as_of="2026-01-01")).status_code == 400

            assert await success("search", query="mechanic employment") == {"nodes": [], "edges": []}
            hybrid = await success("search_hybrid", query="mechanic employment", group_id=other_group)
            assert hybrid == {"nodes": [source["nodes"][0]], "edges": [source["edges"][0]]}
            other_hybrid = await success("search_hybrid", other, query="mechanic employment")
            assert [node["uuid"] for node in other_hybrid["nodes"]] == ["other-lumen-mira"]
            assert [edge["uuid"] for edge in other_hybrid["edges"]] == ["other-lumen-employment"]
            assert (await success("search_hybrid", query="mechanic employment", scope="nodes", limit=1)) == {
                "nodes": hybrid["nodes"], "edges": [],
            }

            assert await success("list_nodes", empty) == {"nodes": [], "next_cursor": None}
            assert await success("list_edges", empty) == {"edges": [], "next_cursor": None}
            assert await success("search", empty, query="Mira") == {"nodes": [], "edges": []}
            assert (await operation("list_nodes", missing)).json() == {"error": "graph_not_found"}

            async def unavailable(*args, **kwargs):
                raise ServiceUnavailable("synthetic failure")

            with monkeypatch.context() as patch:
                patch.setattr(driver, "execute_query", unavailable)
                for name in ("list_nodes", "delete"):
                    failed = await operation(name)
                    assert (failed.status_code, failed.json()) == (502, {"error": "graph_operation_failed"})

            # A bad attachment must not be detached from another project.
            assert (await operation("delete")).status_code == 502
            assert (await success("statistics"))["total_edges"] == 2
            await driver.execute_query("""
                MATCH ()-[e:RELATES_TO {group_id: $group, uuid: 'cross-project-fact'}]->() DELETE e
            """, group=group)

            assert await success("delete", empty) == {"deleted": True}
            assert await success("delete", empty) == {"deleted": False}
            assert await success("delete") == {"deleted": True}
            assert await success("delete") == {"deleted": False}
            assert (await operation("statistics")).status_code == 404
            assert await success("search", other, query="Mira works") == other_matches
            assert (await success("statistics", other))["total_edges"] == 2
            unrelated, _, _ = await driver.execute_query("""
                MATCH (b:Bookkeeping {group_id: $group}), (n:Entity {uuid: 'external-' + $group})
                RETURN count(*) AS count
            """, group=group)
            assert unrelated[0]["count"] == 1
            remaining, _, _ = await driver.execute_query("""
                MATCH (n:Episodic|CivilizationGraph {group_id: $group}) RETURN count(n) AS count
            """, group=group)
            assert remaining[0]["count"] == 0
            indexes, _, _ = await driver.execute_query("""
                SHOW INDEXES YIELD name, type, state WHERE type = 'FULLTEXT' RETURN name, state
            """)
            assert {row["name"] for row in indexes if row["state"] == "ONLINE"} >= {
                "node_name_and_summary", "edge_name_and_fact", "community_name", "episode_content",
            }
    finally:
        try:
            await driver.execute_query("""
                MATCH (n) WHERE n.group_id IN $groups DETACH DELETE n
            """, groups=[group, other_group, empty_group, 'unrelated-' + group])
        finally:
            await runtime.close()
