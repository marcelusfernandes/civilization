import asyncio
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from graphiti_core.embedder.openai import OpenAIEmbedderConfig

from civilization_graph.runtime import GraphRuntime, NativeDimensionEmbedder
from civilization_graph.settings import ConfigurationError, Settings


def test_settings_report_each_missing_category_without_secrets(graph_env):
    graph_env.update(
        GRAPH_NEO4J_URI="bolt://exposed-user:exposed-password@localhost",
        GRAPH_GENERATION_MODEL="",
        GRAPH_EMBEDDING_DIMENSIONS="wrong",
    )
    with pytest.raises(ConfigurationError) as failure:
        Settings.from_env(graph_env)
    message = str(failure.value)
    for name in ("GRAPH_NEO4J_URI", "GRAPH_GENERATION_MODEL", "GRAPH_EMBEDDING_DIMENSIONS"):
        assert name in message
    assert "exposed-password" not in message
    assert graph_env["GRAPH_GENERATION_API_KEY"] not in message


def test_settings_read_secrets_without_include_in_repr(graph_env, tmp_path):
    path = tmp_path / "token"
    path.write_text(graph_env.pop("GRAPH_SERVICE_TOKEN"), encoding="utf-8")
    settings = Settings.from_env(dict(graph_env, GRAPH_SERVICE_TOKEN_FILE=str(path)))
    assert settings.token == path.read_text(encoding="utf-8")
    for secret in (settings.token, settings.database.password, settings.generation.key, settings.embedding.key):
        assert secret not in repr(settings)


@pytest.mark.asyncio
async def test_overlapping_start_waits_for_single_schema_owner(settings):
    release_schema = asyncio.Event()
    started = asyncio.Event()
    closes = AsyncMock()
    query = AsyncMock()

    async def schema():
        started.set()
        await release_schema.wait()

    def factory(settings, resources):
        resources.push_async_callback(closes)
        driver = SimpleNamespace(_init_task=asyncio.create_task(schema()), execute_query=query)
        return SimpleNamespace(driver=driver)

    runtime = GraphRuntime(settings, factory)
    first = asyncio.create_task(runtime.start())
    await started.wait()
    second = asyncio.create_task(runtime.start())
    assert not await runtime.ready()
    release_schema.set()
    await asyncio.gather(first, second)
    await runtime.start()
    query.assert_awaited_once_with("CALL db.awaitIndexes(600)")
    assert await runtime.ready()
    assert runtime.for_project("opaque/id").group_id != runtime.for_project("opaque-id").group_id
    await asyncio.gather(runtime.close(), runtime.close())
    closes.assert_awaited_once()
    assert not await runtime.ready()


@pytest.mark.asyncio
async def test_schema_failure_closes_resources_and_allows_restart(settings):
    close = AsyncMock()
    schema = AsyncMock(side_effect=[OSError("synthetic model key"), None])

    def factory(settings, resources):
        resources.push_async_callback(close)
        driver = SimpleNamespace(_init_task=asyncio.create_task(schema()), execute_query=AsyncMock())
        return SimpleNamespace(driver=driver)

    runtime = GraphRuntime(settings, factory)
    with pytest.raises(OSError):
        await runtime.start()
    close.assert_awaited_once()
    assert not await runtime.ready()
    await runtime.start()
    assert await runtime.ready()
    await runtime.close()
    assert close.await_count == 2


@pytest.mark.asyncio
async def test_unavailable_neo4j_is_bounded_and_unready(settings, unused_tcp_port):
    database = replace(settings.database, uri=f"bolt://127.0.0.1:{unused_tcp_port}")
    runtime = GraphRuntime(replace(settings, database=database, startup_timeout=0.2))
    with pytest.raises(TimeoutError):
        await asyncio.wait_for(runtime.start(), timeout=2)
    await runtime.close()
    assert not await runtime.ready()


@pytest.mark.asyncio
async def test_embedding_validates_single_and_batch_results(settings):
    item = SimpleNamespace(index=0, embedding=[1.0] * settings.embedding_dimensions)
    create = AsyncMock(return_value=SimpleNamespace(data=[item]))
    client = SimpleNamespace(embeddings=SimpleNamespace(create=create))
    config = OpenAIEmbedderConfig(
        embedding_model=settings.embedding.model, embedding_dim=settings.embedding_dimensions,
    )
    embedder = NativeDimensionEmbedder(config, client)
    assert await embedder.create("ok") == item.embedding
    assert await embedder.create_batch(["ok"]) == [item.embedding]
    item.embedding.pop()
    with pytest.raises(ValueError, match="unexpected embedding dimensions"):
        await embedder.create("query")
    item.embedding.extend([1.0, 1.0])
    with pytest.raises(ValueError, match="unexpected embedding dimensions"):
        await embedder.create_batch(["episode"])
