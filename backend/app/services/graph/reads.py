"""Application-facing reads over an already scoped private graph client."""

from dataclasses import dataclass
from typing import Any

from .client import GraphServiceError, ProjectGraphClient


@dataclass(frozen=True)
class ProjectGraphReads:
    """Read a graph using a client constructed with the owning project's graph ID."""

    client: ProjectGraphClient
    page_size: int = 100

    def _pages(self, operation: str, *item_keys: str, **payload: Any):
        cursor = None
        seen_cursors = set()
        while True:
            page = self.client.read(operation, dict(payload, limit=self.page_size, cursor=cursor))
            items = [page.get(key) for key in item_keys]
            if not all(isinstance(batch, list) for batch in items) or "next_cursor" not in page:
                raise GraphServiceError("Invalid graph service page", code="invalid_response")
            yield page
            cursor = page["next_cursor"]
            if cursor is None:
                return
            if not isinstance(cursor, str) or not cursor or cursor in seen_cursors:
                raise GraphServiceError("Graph pagination cursor did not advance", code="invalid_response")
            seen_cursors.add(cursor)

    def list_nodes(self) -> list[dict]:
        """Return every node, following all service continuations."""
        return [node for page in self._pages("list_nodes", "nodes") for node in page["nodes"]]

    def list_edges(self) -> list[dict]:
        """Return every unique edge, with its endpoint names unset."""
        return [edge for page in self._pages("list_edges", "edges") for edge in page["edges"]]

    def get_node(self, uuid: str) -> dict | None:
        """Return a node or None when its UUID is absent from this graph."""
        return self._lookup("get_node", "node", uuid)

    def get_edge(self, uuid: str) -> dict | None:
        """Return a fact with endpoint names or None for a missing UUID."""
        return self._lookup("get_edge", "edge", uuid)

    def _lookup(self, operation: str, key: str, uuid: str) -> dict | None:
        try:
            return self.client.read(operation, {"uuid": uuid})[key]
        except GraphServiceError as exc:
            if exc.status == 404 and exc.code == key + "_not_found":
                return None
            raise

    def neighborhood(self, uuid: str) -> dict | None:
        """Return the queried node, distinct neighbors, and directed incident edges."""
        neighbors = {}
        edges = []
        try:
            for page in self._pages("neighborhood", "nodes", "edges", uuid=uuid):
                node = page["node"]
                neighbors.update((item["uuid"], item) for item in page["nodes"])
                edges.extend(page["edges"])
        except GraphServiceError as exc:
            if exc.status == 404 and exc.code == "node_not_found":
                return None
            raise
        return {"node": node, "nodes": list(neighbors.values()), "edges": edges}

    def search(self, query: str, *, scope: str = "both", limit: int = 20, as_of: str | None = None) -> dict:
        """Return matching nodes and edges; as_of selects facts valid at that instant."""
        return self.client.read("search", {"query": query, "scope": scope, "limit": limit, "as_of": as_of})

    def search_hybrid(self, query: str, *, scope: str = "both", limit: int = 20) -> dict:
        """Return nodes and facts from Graphiti's text and vector search with RRF."""
        return self.client.read("search_hybrid", {"query": query, "scope": scope, "limit": limit})

    def statistics(self) -> dict:
        """Return counts and type distributions alongside the application graph ID."""
        return dict(self.client.read("statistics", {}), graph_id=self.client.graph_id)

    def graph_data(self) -> dict:
        """Return inspector data with names resolved across all node and edge pages."""
        nodes = self.list_nodes()
        edges = self.list_edges()
        names = {node["uuid"]: node["name"] for node in nodes}
        return {
            "graph_id": self.client.graph_id,
            "nodes": nodes,
            "edges": [
                dict(
                    edge,
                    source_node_name=names.get(edge["source_node_uuid"]),
                    target_node_name=names.get(edge["target_node_uuid"]),
                )
                for edge in edges
            ],
            "node_count": len(nodes),
            "edge_count": len(edges),
        }

    def delete(self) -> bool:
        """Remove this graph. False means it was already absent; other failures propagate."""
        return self.client.read("delete", {})["deleted"]
