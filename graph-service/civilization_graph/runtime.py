import asyncio
from collections.abc import Awaitable, Callable
from contextlib import AsyncExitStack
from dataclasses import dataclass
from hashlib import sha256
import logging

from graphiti_core import Graphiti
from graphiti_core.cross_encoder.client import CrossEncoderClient
from graphiti_core.driver.neo4j_driver import Neo4jDriver
from graphiti_core.embedder.openai import OpenAIEmbedder, OpenAIEmbedderConfig
from graphiti_core.graph_queries import get_fulltext_indices, get_range_indices
from graphiti_core.llm_client.config import LLMConfig
from graphiti_core.llm_client.openai_generic_client import OpenAIGenericClient
from openai import AsyncOpenAI

from .settings import Settings


class RuntimeUnavailable(RuntimeError):
    pass


class NativeDimensionEmbedder(OpenAIEmbedder):
    """Require the configured native dimensions on both graph reads and writes."""

    async def create(self, input_data):
        return (await self._embed(input_data, expected_count=1))[0]

    async def create_batch(self, input_data_list):
        if not input_data_list:
            return []
        return await self._embed(input_data_list, expected_count=len(input_data_list))

    async def _embed(self, inputs, expected_count: int):
        result = await self.client.embeddings.create(input=inputs, model=self.config.embedding_model)
        indices = [item.index for item in result.data]
        if (
            len(indices) != expected_count or any(type(index) is not int for index in indices)
            or sorted(indices) != list(range(expected_count))
        ):
            raise ValueError("Provider returned unexpected embedding indices")
        vectors = [item.embedding for item in sorted(result.data, key=lambda item: item.index)]
        if not vectors or any(len(vector) != self.config.embedding_dim for vector in vectors):
            raise ValueError("Provider returned unexpected embedding dimensions")
        return vectors


class StartupNeo4jDriver(Neo4jDriver):
    async def build_indices_and_constraints(self, delete_existing: bool = False):
        # The pinned Graphiti driver starts this coroutine once on construction.
        # Run its DDL serially so a failed or cancelled startup leaves no sibling queries.
        if delete_existing:
            raise ValueError("Graph service bootstrap cannot delete indexes")
        await self.execute_query("RETURN 1")
        await self.execute_query(
            "CREATE CONSTRAINT civilization_graph_group IF NOT EXISTS "
            "FOR (g:CivilizationGraph) REQUIRE g.group_id IS UNIQUE"
        )
        for index in get_range_indices(self.provider) + get_fulltext_indices(self.provider):
            await self._execute_index_query(index)


class RRFRankingOnly(CrossEncoderClient):
    async def rank(self, query, passages):
        raise RuntimeError("Select Graphiti's reciprocal rank fusion search recipe")


@dataclass(frozen=True)
class ProjectGraph:
    graph: Graphiti
    group_id: str


def valid_project_id(project_id: object) -> bool:
    if not isinstance(project_id, str) or not project_id.strip() or len(project_id) > 256:
        return False
    try:
        project_id.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return not any(ord(character) < 32 or ord(character) == 127 for character in project_id)


def create_graph(settings: Settings, resources: AsyncExitStack) -> Graphiti:
    from .episode_writer import IngestionGraphiti

    # Upstream log records can include request content and provider errors.
    # The service boundary records only the exception class.
    for namespace in ("graphiti_core", "neo4j", "openai", "httpx", "httpcore"):
        logging.getLogger(namespace).setLevel(logging.CRITICAL + 1)

    generation = AsyncOpenAI(
        base_url=settings.generation.url, api_key=settings.generation.key,
        timeout=settings.operation_timeout, max_retries=0,
    )
    resources.push_async_callback(generation.close)
    embedding = AsyncOpenAI(
        base_url=settings.embedding.url, api_key=settings.embedding.key,
        timeout=settings.operation_timeout, max_retries=0,
    )
    resources.push_async_callback(embedding.close)

    database = settings.database
    driver = StartupNeo4jDriver(database.uri, database.user, database.password, database.database)
    resources.push_async_callback(driver.close)
    return IngestionGraphiti(
        graph_driver=driver,
        llm_client=OpenAIGenericClient(
            config=LLMConfig(model=settings.generation.model, small_model=settings.generation.model),
            client=generation,
        ),
        embedder=NativeDimensionEmbedder(
            config=OpenAIEmbedderConfig(
                embedding_model=settings.embedding.model, embedding_dim=settings.embedding_dimensions,
            ),
            client=embedding,
        ),
        cross_encoder=RRFRankingOnly(),
    )


def _schema_task(graph: Graphiti) -> Awaitable:
    # Graphiti 0.32.1 schedules this task in the running service loop.
    # Await the existing owner instead of issuing a second set of DDL.
    task = graph.driver._init_task
    if task is None:
        raise RuntimeError("Neo4j driver was constructed outside the service loop")
    return task


class GraphRuntime:
    def __init__(
        self,
        settings: Settings,
        factory: Callable[[Settings, AsyncExitStack], Graphiti] = create_graph,
    ):
        self.settings = settings
        self._factory = factory
        self._lock = asyncio.Lock()
        self._graph: Graphiti | None = None
        self._resources: AsyncExitStack | None = None

    async def start(self) -> None:
        async with self._lock:
            if self._graph is not None:
                return
            resources = AsyncExitStack()
            try:
                async with asyncio.timeout(self.settings.startup_timeout):
                    graph = self._factory(self.settings, resources)
                    await _schema_task(graph)
                    await graph.driver.execute_query("CALL db.awaitIndexes(600)")
            except BaseException:
                async with asyncio.timeout(self.settings.shutdown_timeout):
                    await resources.aclose()
                raise
            self._resources = resources
            self._graph = graph

    async def close(self) -> None:
        async with self._lock:
            self._graph = None
            resources, self._resources = self._resources, None
            if resources is not None:
                async with asyncio.timeout(self.settings.shutdown_timeout):
                    await resources.aclose()

    async def ready(self) -> bool:
        graph = self._graph
        if graph is None:
            return False
        async with asyncio.timeout(self.settings.health_timeout):
            await graph.driver.execute_query("RETURN 1")
        return True

    def for_project(self, project_id: str) -> ProjectGraph:
        if not valid_project_id(project_id):
            raise ValueError("A valid graph_id is required")
        if self._graph is None:
            raise RuntimeUnavailable("Graph service is unavailable")
        group_id = "civ_" + sha256(project_id.encode("utf-8")).hexdigest()
        return ProjectGraph(self._graph, group_id)
