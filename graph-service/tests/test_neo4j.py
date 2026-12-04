import asyncio
from dataclasses import replace
import os

import pytest

from civilization_graph.runtime import GraphRuntime


@pytest.mark.neo4j
@pytest.mark.asyncio
async def test_repeated_overlapping_startup_with_real_neo4j(settings):
    uri = os.environ.get("GRAPH_TEST_NEO4J_URI")
    if not uri:
        pytest.skip("Supply a disposable Neo4j database")
    database = replace(settings.database, uri=uri, password=os.environ["GRAPH_TEST_NEO4J_PASSWORD"])
    runtime = GraphRuntime(replace(settings, database=database))
    for _ in range(2):
        try:
            await asyncio.gather(*(runtime.start() for _ in range(6)))
            assert await runtime.ready()
            project = runtime.for_project("synthetic/project")
            indexes, _, _ = await project.graph.driver.execute_query(
                "SHOW INDEXES YIELD name, state, type WHERE type = 'FULLTEXT' RETURN name, state"
            )
            assert len(indexes) >= 4
            assert {row["state"] for row in indexes} == {"ONLINE"}
            assert "edge_name_and_fact" in {row["name"] for row in indexes}
            assert project.graph is runtime.for_project("other/project").graph
        finally:
            await runtime.close()
        assert not await runtime.ready()
