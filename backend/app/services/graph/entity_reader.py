"""Read simulation entities from one local project graph."""

from ..entity_reader import EntityNode, EntityReader, add_entity_context
from .client import GraphServiceError
from .reads import ProjectGraphReads


class GraphEntityReader(EntityReader):
    def __init__(self, reads: ProjectGraphReads):
        self.reads = reads

    def _validate_graph(self, graph_id: str) -> None:
        if self.reads.client.graph_id != graph_id:
            raise GraphServiceError("Simulation graph does not match its project.", status=409, code="graph_provider_conflict")

    def get_all_nodes(self, graph_id: str) -> list[dict]:
        self._validate_graph(graph_id)
        return self.reads.list_nodes()

    def get_all_edges(self, graph_id: str) -> list[dict]:
        self._validate_graph(graph_id)
        return self.reads.list_edges()

    def get_entity_with_context(self, graph_id: str, entity_uuid: str) -> EntityNode | None:
        self._validate_graph(graph_id)
        context = self.reads.neighborhood(entity_uuid)
        if context is None:
            return None
        node = context["node"]
        entity = EntityNode(
            uuid=node["uuid"], name=node["name"], labels=node["labels"],
            summary=node["summary"], attributes=node["attributes"],
        )
        neighbors = {item["uuid"]: item for item in context["nodes"]}
        add_entity_context(entity, context["edges"], neighbors)
        return entity
