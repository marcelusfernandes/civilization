"""Report evidence from the private Graphiti project graph."""

from datetime import datetime, timezone
from typing import Any

from .graph.client import GraphServiceError
from .graph.reads import ProjectGraphReads
from .zep_tools import EdgeInfo, NodeInfo, PanoramaResult, SearchResult, ZepToolsService


def _timestamp(value: str | None) -> datetime | None:
    if value is None:
        return None
    parsed = datetime.fromisoformat(value)
    return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed


def _evidence_status(edge: dict, now: datetime) -> str:
    invalid = _timestamp(edge.get("invalid_at"))
    expired = _timestamp(edge.get("expired_at"))
    valid = _timestamp(edge.get("valid_at"))
    if invalid is not None and invalid <= now:
        return "invalidated"
    if expired is not None and expired <= now:
        return "expired"
    if valid is not None and now < valid:
        return "future"
    return "current"


def _edge_info(edge: dict, now: datetime) -> EdgeInfo:
    return EdgeInfo(
        uuid=edge["uuid"],
        name=edge["name"],
        fact=edge["fact"],
        source_node_uuid=edge["source_node_uuid"],
        target_node_uuid=edge["target_node_uuid"],
        source_node_name=edge.get("source_node_name"),
        target_node_name=edge.get("target_node_name"),
        created_at=edge.get("created_at"),
        valid_at=edge.get("valid_at"),
        invalid_at=edge.get("invalid_at"),
        expired_at=edge.get("expired_at"),
        metadata={key: edge[key] for key in ("attributes", "episodes", "fact_type") if key in edge}
        | {"evidence_status": _evidence_status(edge, now)},
    )


def _node_info(node: dict) -> NodeInfo:
    return NodeInfo(node["uuid"], node["name"], node["labels"], node["summary"], node["attributes"])


class GraphitiReportTools(ZepToolsService):
    """Reuse report orchestration and OASIS interviews with scoped graph reads."""

    def __init__(self, reads: ProjectGraphReads, *, simulation_id: str | None = None, llm_client=None):
        self.reads = reads
        self.simulation_id = simulation_id
        self._llm_client = llm_client

    def _scoped(self, graph_id: str) -> ProjectGraphReads:
        if graph_id != self.reads.client.graph_id:
            raise GraphServiceError("The requested graph does not match the report project.", code="graph_provider_conflict")
        return self.reads

    def search_graph(
        self, graph_id: str, query: str, limit: int = 10, scope: str = "edges", *, as_of: str | None = None
    ) -> SearchResult:
        reads = self._scoped(graph_id)
        if not isinstance(query, str) or not query.strip():
            raise ValueError("Graph search query must be a non-empty string")
        limit = int(limit)
        if limit < 1:
            raise ValueError("Graph search limit must be at least 1")
        query_text = " ".join(query.split())[:1024]
        options = {"scope": scope, "limit": min(limit, 500)}
        matches = (
            reads.search_hybrid(query_text, **options)
            if as_of is None
            else reads.search(query_text, as_of=as_of, **options)
        )
        now = datetime.now(timezone.utc)
        edges = [dict(edge, evidence_status=_evidence_status(edge, now)) for edge in matches["edges"]]
        facts = [
            edge["fact"] for edge in edges
            if edge.get("fact") and (edge["evidence_status"] == "current" or as_of is not None)
        ]
        return SearchResult(
            facts=facts, edges=edges, nodes=matches["nodes"], query=query, total_count=len(facts),
            graph_evidence=True, as_of=as_of,
        )

    def quick_search(self, graph_id: str, query: str, limit: int = 10, *, as_of: str | None = None) -> SearchResult:
        return self.search_graph(graph_id, query, limit=limit, as_of=as_of)

    def get_all_nodes(self, graph_id: str) -> list[NodeInfo]:
        return [_node_info(node) for node in self._scoped(graph_id).list_nodes()]

    def get_all_edges(self, graph_id: str, include_temporal: bool = True) -> list[EdgeInfo]:
        now = datetime.now(timezone.utc)
        return [_edge_info(edge, now) for edge in self._scoped(graph_id).list_edges()]

    def get_node_detail(self, node_uuid: str) -> NodeInfo | None:
        node = self.reads.get_node(node_uuid)
        return _node_info(node) if node is not None else None

    def get_node_edges(self, graph_id: str, node_uuid: str) -> list[EdgeInfo]:
        result = self._scoped(graph_id).neighborhood(node_uuid)
        now = datetime.now(timezone.utc)
        return [_edge_info(edge, now) for edge in result["edges"]] if result is not None else []

    def get_graph_statistics(self, graph_id: str) -> dict[str, Any]:
        return self._scoped(graph_id).statistics()

    def panorama_search(
        self, graph_id: str, query: str, include_expired: bool = True, limit: int = 50
    ) -> PanoramaResult:
        matches = self.search_graph(graph_id, query, limit=limit, scope="both")
        now = datetime.now(timezone.utc)
        edges = [_edge_info(edge, now) for edge in matches.edges]
        active = [edge for edge in edges if edge.metadata["evidence_status"] == "current"]
        historical = [edge for edge in edges if edge.metadata["evidence_status"] in {"expired", "invalidated"}]
        nodes = [_node_info(node) for node in matches.nodes]
        selected = active + (historical if include_expired else [])
        return PanoramaResult(
            query=query, all_nodes=nodes, all_edges=selected,
            active_facts=[edge.fact for edge in active if edge.fact],
            historical_facts=[edge.to_text(include_temporal=True) for edge in historical if edge.fact] if include_expired else [],
            total_nodes=len(nodes), total_edges=len(selected),
            active_count=len(active), historical_count=len(historical), graph_evidence=True,
        )

    def interview_agents(self, simulation_id: str, *args, **kwargs):
        if simulation_id != self.simulation_id or not self.simulation_id:
            raise ValueError("The requested interview does not match the report simulation.")
        result = super().interview_agents(simulation_id, *args, **kwargs)
        result.simulation_id = simulation_id
        return result
