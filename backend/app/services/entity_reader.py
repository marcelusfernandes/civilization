"""Entity selection and context shared by graph providers."""

from abc import ABC, abstractmethod
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set

from ..utils.logger import get_logger

logger = get_logger("civilization.entity_reader")


@dataclass
class EntityNode:
    """Data for an entity node."""
    uuid: str
    name: str
    labels: List[str]
    summary: str
    attributes: Dict[str, Any]
    # Related edges
    related_edges: List[Dict[str, Any]] = field(default_factory=list)
    # Related nodes
    related_nodes: List[Dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "uuid": self.uuid,
            "name": self.name,
            "labels": self.labels,
            "summary": self.summary,
            "attributes": self.attributes,
            "related_edges": self.related_edges,
            "related_nodes": self.related_nodes,
        }

    def get_entity_type(self) -> Optional[str]:
        """Return the entity type, excluding the default Entity label."""
        for label in self.labels:
            if label not in ["Entity", "Node"]:
                return label
        return None


@dataclass
class FilteredEntities:
    """Collection of filtered entities."""
    entities: List[EntityNode]
    entity_types: Set[str]
    total_count: int
    filtered_count: int

    def to_dict(self) -> Dict[str, Any]:
        return {
            "entities": [e.to_dict() for e in self.entities],
            "entity_types": list(self.entity_types),
            "total_count": self.total_count,
            "filtered_count": self.filtered_count,
        }


def add_entity_context(entity: EntityNode, edges: list[dict], nodes: dict[str, dict]) -> None:
    neighbors = {}
    for edge in edges:
        relation = {"edge_name": edge["name"], "fact": edge["fact"]}
        if edge["source_node_uuid"] == entity.uuid:
            other = edge["target_node_uuid"]
            relation.update(direction="outgoing", target_node_uuid=other)
        else:
            other = edge["source_node_uuid"]
            relation.update(direction="incoming", source_node_uuid=other)
        entity.related_edges.append(relation)
        if other in nodes:
            node = nodes[other]
            neighbors[other] = {
                "uuid": other, "name": node["name"], "labels": node["labels"],
                "summary": node.get("summary", ""),
            }
    entity.related_nodes = list(neighbors.values())


class EntityReader(ABC):
    """Select simulation entities consistently across graph providers."""

    @abstractmethod
    def get_all_nodes(self, graph_id: str) -> list[dict]:
        """Return the complete node list."""

    @abstractmethod
    def get_all_edges(self, graph_id: str) -> list[dict]:
        """Return the complete list of directed edges."""

    def filter_defined_entities(
        self,
        graph_id: str,
        defined_entity_types: Optional[List[str]] = None,
        enrich_with_edges: bool = True
    ) -> FilteredEntities:
        """
        Select nodes with predefined entity types.

        Filtering rules:
        - Skip nodes whose only label is "Entity".
        - Keep nodes with a label other than "Entity" and "Node".

        Args:
            graph_id: Graph ID.
            defined_entity_types: Optional list of entity types to keep.
            enrich_with_edges: Whether to fetch related edges for each entity.

        Returns:
            FilteredEntities: Collection of filtered entities.
        """
        logger.info(f"Filtering entities in graph {graph_id}...")

        # Fetch all nodes.
        all_nodes = self.get_all_nodes(graph_id)
        total_count = len(all_nodes)

        # Fetch all edges for relationship lookups.
        all_edges = self.get_all_edges(graph_id) if enrich_with_edges else []

        node_map = {node["uuid"]: node for node in all_nodes}
        incident = defaultdict(list)
        for edge in all_edges:
            source = edge["source_node_uuid"]
            target = edge["target_node_uuid"]
            incident[source].append(edge)
            if source != target:
                incident[target].append(edge)

        # Select matching entities.
        filtered_entities = []
        entity_types_found = set()

        for node in all_nodes:
            labels = node.get("labels", [])

            # Require at least one label other than "Entity" and "Node".
            custom_labels = [l for l in labels if l not in ["Entity", "Node"]]

            if not custom_labels:
                # Skip nodes with only default labels.
                continue

            # Check against the predefined types when supplied.
            if defined_entity_types:
                matching_labels = [l for l in custom_labels if l in defined_entity_types]
                if not matching_labels:
                    continue
                entity_type = matching_labels[0]
            else:
                entity_type = custom_labels[0]

            entity_types_found.add(entity_type)

            # Build the entity node.
            entity = EntityNode(
                uuid=node["uuid"],
                name=node["name"],
                labels=labels,
                summary=node["summary"],
                attributes=node["attributes"],
            )

            add_entity_context(entity, incident[node["uuid"]], node_map)

            filtered_entities.append(entity)

        logger.info(f"Entity filtering complete: {total_count} nodes, {len(filtered_entities)} matched, "
                   f"entity types: {entity_types_found}")

        return FilteredEntities(
            entities=filtered_entities,
            entity_types=entity_types_found,
            total_count=total_count,
            filtered_count=len(filtered_entities),
        )

    def get_entities_by_type(
        self,
        graph_id: str,
        entity_type: str,
        enrich_with_edges: bool = True
    ) -> List[EntityNode]:
        """
        Get all entities of the specified type.

        Args:
            graph_id: Graph ID.
            entity_type: Entity type, such as "Student" or "PublicFigure".
            enrich_with_edges: Whether to fetch related edges.

        Returns:
            List of entities.
        """
        result = self.filter_defined_entities(
            graph_id=graph_id,
            defined_entity_types=[entity_type],
            enrich_with_edges=enrich_with_edges
        )
        return result.entities
