"""Atomic episode commits for the service's pinned Graphiti release."""

from contextvars import ContextVar
from uuid import NAMESPACE_URL, uuid5

from graphiti_core import Graphiti
from graphiti_core.utils.bulk_utils import add_nodes_and_edges_bulk_tx
from graphiti_core.utils.maintenance.edge_operations import build_episodic_edges

from .protocol import OperationError


_activity: ContextVar[tuple[str, str, str] | None] = ContextVar("activity", default=None)
_document_chunk: ContextVar[tuple[str, int] | None] = ContextVar("document_chunk", default=None)


def episode_uuid(group_id: str, ingestion_id: str, index: int) -> str:
    return str(uuid5(NAMESPACE_URL, f"civilization:{group_id}:{ingestion_id}:{index}"))


def activity_episode_uuid(group_id: str, activity_id: str) -> str:
    return str(uuid5(NAMESPACE_URL, f"civilization:activity:{group_id}:{activity_id}"))


class IngestionGraphiti(Graphiti):
    async def add_activity_episode(self, ingestion_id: str, activity_id: str, digest: str, **kwargs):
        token = _activity.set((ingestion_id, activity_id, digest))
        try:
            return await self.add_episode(**kwargs)
        finally:
            _activity.reset(token)

    async def add_document_episode(self, ingestion_id: str, index: int, **kwargs):
        token = _document_chunk.set((ingestion_id, index))
        try:
            return await self.add_episode(name=f"Document chunk {index + 1}", **kwargs)
        finally:
            _document_chunk.reset(token)

    async def _extract_and_resolve_edges(
        self, episode, extracted_nodes, previous_episodes, edge_type_map,
        group_id, edge_types, nodes, uuid_map, strict_edge_types=False, **kwargs,
    ):
        results = await super()._extract_and_resolve_edges(
            episode, extracted_nodes, previous_episodes, edge_type_map,
            group_id, edge_types, nodes, uuid_map,
            strict_edge_types=strict_edge_types or _document_chunk.get() is not None, **kwargs,
        )
        if _document_chunk.get() is None:
            return results

        labels = {node.uuid: node.labels for node in nodes}
        for edge in results[0]:
            if not any(
                edge.name in edge_type_map.get((source, target), ())
                for source in labels[edge.source_node_uuid]
                for target in labels[edge.target_node_uuid]
            ):
                raise OperationError(502, "extracted_edge_outside_ontology")
        return results

    async def _process_episode_data(
        self, episode, nodes, entity_edges, now, group_id, saga=None,
        saga_previous_episode_uuid=None, node_episode_index_map=None, clients=None,
    ):
        chunk = _document_chunk.get()
        activity = _activity.get()
        if chunk is None and activity is None:
            return await super()._process_episode_data(
                episode, nodes, entity_edges, now, group_id, saga,
                saga_previous_episode_uuid, node_episode_index_map, clients,
            )

        # Graphiti 0.32.1 requires an existing episode when given an explicit
        # UUID. Install the stable UUID at the write boundary so that readers
        # only see fully extracted episodes.
        if activity is not None:
            ingestion_id, activity_id, digest = activity
            stable_uuid = activity_episode_uuid(group_id, activity_id)
        else:
            ingestion_id, index = chunk
            stable_uuid = episode_uuid(group_id, ingestion_id, index)
        upstream_uuid = episode.uuid
        episode.uuid = stable_uuid
        for edge in entity_edges:
            edge.episodes = [episode.uuid if item == upstream_uuid else item for item in edge.episodes]
        episodic_edges = build_episodic_edges(nodes, [episode.uuid], now, node_episode_index_map)
        episode.entity_edges = [edge.uuid for edge in entity_edges]
        driver = clients.driver

        async def commit(tx):
            # Lock before reading the checkpoint. A concurrent retry may have
            # started extraction while an earlier write was still committing.
            marker = await tx.run(
                "MATCH (g:CivilizationGraph {group_id: $group_id}) "
                "SET g.write_version = coalesce(g.write_version, 0) + 1 "
                "RETURN g.ingestion_id AS ingestion_id, g.completed_count AS completed_count",
                group_id=group_id,
            )
            row = await marker.single()
            if row is None:
                raise OperationError(404, "graph_not_found")
            if row["ingestion_id"] != ingestion_id:
                raise OperationError(409, "ingestion_conflict")
            if activity is None:
                if row["completed_count"] < index:
                    raise OperationError(409, "ingestion_conflict")
                if row["completed_count"] > index:
                    return
            else:
                result = await tx.run(
                    "MATCH (e:Episodic {group_id: $group_id, uuid: $uuid}) "
                    "RETURN e.activity_digest AS digest",
                    group_id=group_id, uuid=stable_uuid,
                )
                existing = await result.single()
                if existing is not None:
                    if existing["digest"] != digest:
                        raise OperationError(409, "activity_conflict")
                    return

            await add_nodes_and_edges_bulk_tx(
                tx, [episode], episodic_edges, nodes, entity_edges, clients.embedder, driver,
            )
            if activity is None:
                await tx.run(
                    "MATCH (g:CivilizationGraph {group_id: $group_id}) "
                    "SET g.completed_count = g.completed_count + 1",
                    group_id=group_id,
                )
            else:
                await tx.run(
                    "MATCH (e:Episodic {group_id: $group_id, uuid: $uuid}) "
                    "SET e.activity_digest = $digest",
                    group_id=group_id, uuid=stable_uuid, digest=digest,
                )

        session = driver.session()
        try:
            await session.execute_write(commit)
        finally:
            await session.close()
        return episodic_edges, episode
