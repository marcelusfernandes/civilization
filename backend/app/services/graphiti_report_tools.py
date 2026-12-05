"""Report evidence from the private Graphiti project graph."""

import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from ..utils.llm_client import LLMClient
from ..utils.locale import t
from ..utils.logger import get_logger

from .graph.client import GraphServiceError
from .graph.reads import ProjectGraphReads
logger = get_logger("civilization.graphiti_report_tools")


def _fact_citation(edge: dict) -> str:
    metadata = {key: edge.get(key) for key in (
        "uuid", "fact_type", "source_node_uuid", "target_node_uuid", "created_at", "valid_at",
        "invalid_at", "expired_at", "episodes", "evidence_status",
    )}
    return f'{edge["fact"]} [graph evidence {json.dumps(metadata, ensure_ascii=False)}]'


@dataclass
class SearchResult:
    """Facts and related graph items from a search."""
    facts: List[str]
    edges: List[Dict[str, Any]]
    nodes: List[Dict[str, Any]]
    query: str
    total_count: int
    graph_evidence: bool = False
    as_of: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "facts": self.facts,
            "edges": self.edges,
            "nodes": self.nodes,
            "query": self.query,
            "total_count": self.total_count,
            **({"as_of": self.as_of} if self.as_of is not None else {}),
        }

    def to_text(self) -> str:
        """Format search results and citations for the model."""
        text_parts = [f"Search query: {self.query}", f"Relevant results: {self.total_count}"]

        if self.graph_evidence:
            heading = f"Business validity at {self.as_of}" if self.as_of else "Current graph facts"
            text_parts.append(f"\n### {heading}")
            accepted = [edge for edge in self.edges if edge.get("fact") in self.facts
                        and (self.as_of is not None or edge["evidence_status"] == "current")]
            text_parts.extend(_fact_citation(edge) for edge in accepted)
            if not accepted:
                text_parts.append("No matching facts in this validity window.")
            return "\n".join(text_parts)

        if self.facts:
            text_parts.append("\n### Related facts")
            for i, fact in enumerate(self.facts, 1):
                text_parts.append(f"{i}. {fact}")

        else:
            text_parts.append("No matching facts returned.")
        return "\n".join(text_parts)


@dataclass
class NodeInfo:
    """Node details returned by the graph."""
    uuid: str
    name: str
    labels: List[str]
    summary: str
    attributes: Dict[str, Any]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "uuid": self.uuid,
            "name": self.name,
            "labels": self.labels,
            "summary": self.summary,
            "attributes": self.attributes
        }

    def to_text(self) -> str:
        """Format node details and a summary."""
        entity_type = next((l for l in self.labels if l not in ["Entity", "Node"]), "Unknown type")
        return f"Entity: {self.name} (type: {entity_type})\nSummary: {self.summary}"


@dataclass
class EdgeInfo:
    """A relationship and its temporal metadata."""
    uuid: str
    name: str
    fact: str
    source_node_uuid: str
    target_node_uuid: str
    source_node_name: Optional[str] = None
    target_node_name: Optional[str] = None
    created_at: Optional[str] = None
    valid_at: Optional[str] = None
    invalid_at: Optional[str] = None
    expired_at: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "uuid": self.uuid,
            "name": self.name,
            "fact": self.fact,
            "source_node_uuid": self.source_node_uuid,
            "target_node_uuid": self.target_node_uuid,
            "source_node_name": self.source_node_name,
            "target_node_name": self.target_node_name,
            "created_at": self.created_at,
            "valid_at": self.valid_at,
            "invalid_at": self.invalid_at,
            "expired_at": self.expired_at,
            **self.metadata,
        }

    def to_text(self, include_temporal: bool = False) -> str:
        """Format a relationship and optionally include its validity dates."""
        source = self.source_node_name or self.source_node_uuid[:8]
        target = self.target_node_name or self.target_node_uuid[:8]
        base_text = f"Relationship: {source} --[{self.name}]--> {target}\nFact: {self.fact}"

        if include_temporal:
            valid_at = self.valid_at or "Unknown"
            invalid_at = self.invalid_at or "present"
            base_text += f"\nValidity: {valid_at} - {invalid_at}"
            if self.expired_at:
                base_text += f" (expired: {self.expired_at})"

        return base_text

    @property
    def is_expired(self) -> bool:
        """Return whether the relationship record has expired."""
        return self.expired_at is not None

    @property
    def is_invalid(self) -> bool:
        """Return whether the relationship has been invalidated."""
        return self.invalid_at is not None


@dataclass
class InsightForgeResult:
    """Combined facts, entities, and relationship chains for a set of subquestions."""
    query: str
    simulation_requirement: str
    sub_queries: List[str]

    semantic_facts: List[str] = field(default_factory=list)
    entity_insights: List[Dict[str, Any]] = field(default_factory=list)
    relationship_chains: List[str] = field(default_factory=list)

    total_facts: int = 0
    total_entities: int = 0
    total_relationships: int = 0
    evidence: List[Dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "query": self.query,
            "simulation_requirement": self.simulation_requirement,
            "sub_queries": self.sub_queries,
            "semantic_facts": self.semantic_facts,
            "entity_insights": self.entity_insights,
            "relationship_chains": self.relationship_chains,
            "total_facts": self.total_facts,
            "total_entities": self.total_entities,
            "total_relationships": self.total_relationships,
            **({"evidence": self.evidence} if self.evidence else {}),
        }

    def to_text(self) -> str:
        """Format subquestions, evidence, and relationships for the model."""
        text_parts = [
            f"## Simulation Forecast Analysis",
            f"Analysis question: {self.query}",
            f"Simulation scenario: {self.simulation_requirement}",
            f"\n### Evidence statistics",
            f"- Relevant facts: {self.total_facts}",
            f"- Entities: {self.total_entities}",
            f"- Relationship chains: {self.total_relationships}"
        ]

        if self.sub_queries:
            text_parts.append(f"\n### Subquestions")
            for i, sq in enumerate(self.sub_queries, 1):
                text_parts.append(f"{i}. {sq}")

        if self.evidence:
            text_parts.append("\n### Current graph facts")
            text_parts.extend(_fact_citation(edge) for edge in self.evidence)
        elif self.semantic_facts:
            text_parts.append(f"\n### Key facts")
            for i, fact in enumerate(self.semantic_facts, 1):
                text_parts.append(f"{i}. \"{fact}\"")

        if self.entity_insights:
            text_parts.append(f"\n### Key entities")
            for entity in self.entity_insights:
                text_parts.append(f"- **{entity.get('name', 'Unknown')}** ({entity.get('type', 'Entity')})")
                if entity.get('summary'):
                    text_parts.append(f"  Summary: \"{entity.get('summary')}\"")
                if entity.get('related_facts'):
                    text_parts.append(f"  Related facts: {len(entity.get('related_facts', []))}")

        if self.relationship_chains:
            text_parts.append(f"\n### Relationship chains")
            for chain in self.relationship_chains:
                text_parts.append(f"- {chain}")

        return "\n".join(text_parts)


@dataclass
class PanoramaResult:
    """Broad graph search results, including historical evidence."""
    query: str

    all_nodes: List[NodeInfo] = field(default_factory=list)
    all_edges: List[EdgeInfo] = field(default_factory=list)
    # Facts currently valid in the simulation.
    active_facts: List[str] = field(default_factory=list)
    # Historical facts, including expired and invalidated records.
    historical_facts: List[str] = field(default_factory=list)

    total_nodes: int = 0
    total_edges: int = 0
    active_count: int = 0
    historical_count: int = 0
    graph_evidence: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "query": self.query,
            "all_nodes": [n.to_dict() for n in self.all_nodes],
            "all_edges": [e.to_dict() for e in self.all_edges],
            "active_facts": self.active_facts,
            "historical_facts": self.historical_facts,
            "total_nodes": self.total_nodes,
            "total_edges": self.total_edges,
            "active_count": self.active_count,
            "historical_count": self.historical_count
        }

    def to_text(self) -> str:
        """Format current and historical evidence without truncation."""
        text_parts = [
            f"## Panorama Search Results",
            f"Query: {self.query}",
            f"\n### Statistics",
            f"- Total nodes: {self.total_nodes}",
            f"- Total edges: {self.total_edges}",
            f"- Active facts: {self.active_count}",
            f"- Historical or expired facts: {self.historical_count}"
        ]

        if self.graph_evidence:
            for status in ("current", "invalidated", "expired"):
                text_parts.append(f"\n### {status.capitalize()} graph facts")
                facts = [
                    _fact_citation(edge.to_dict()) for edge in self.all_edges
                    if edge.fact and edge.metadata["evidence_status"] == status
                ]
                text_parts.extend(facts or ["No matching facts returned."])
            return "\n".join(text_parts)

        # Facts currently valid in the simulation.
        if self.active_facts:
            text_parts.append(f"\n### Active facts")
            for i, fact in enumerate(self.active_facts, 1):
                text_parts.append(f"{i}. \"{fact}\"")

        # Keep the original evidence intact.
        if self.historical_facts:
            text_parts.append(f"\n### Historical or expired facts")
            for i, fact in enumerate(self.historical_facts, 1):
                text_parts.append(f"{i}. \"{fact}\"")

        # Keep the original evidence intact.
        if self.all_nodes:
            text_parts.append(f"\n### Entities")
            for node in self.all_nodes:
                entity_type = next((l for l in node.labels if l not in ["Entity", "Node"]), "Entity")
                text_parts.append(f"- **{node.name}** ({entity_type})")

        return "\n".join(text_parts)


@dataclass
class AgentInterview:
    """One simulated agent's profile, questions, platform responses, and quotes."""
    agent_name: str
    agent_role: str
    agent_bio: str
    question: str
    response: str
    key_quotes: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "agent_name": self.agent_name,
            "agent_role": self.agent_role,
            "agent_bio": self.agent_bio,
            "question": self.question,
            "response": self.response,
            "key_quotes": self.key_quotes
        }

    def to_text(self) -> str:
        text = f"**{self.agent_name}** ({self.agent_role})\n"
        text += f"_Profile: {self.agent_bio}_\n\n"
        text += f"**Q:** {self.question}\n\n"
        text += f"**A:** {self.response}\n"
        if self.key_quotes:
            text += "\n**Key quotes:**\n"
            for quote in self.key_quotes:
                text += f'> "{quote}"\n'
        return text


@dataclass
class InterviewResult:
    """The combined interviews, selection rationale, and summary."""
    interview_topic: str
    interview_questions: List[str]

    selected_agents: List[Dict[str, Any]] = field(default_factory=list)
    interviews: List[AgentInterview] = field(default_factory=list)

    selection_reasoning: str = ""
    summary: str = ""

    total_agents: int = 0
    interviewed_count: int = 0
    simulation_id: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "interview_topic": self.interview_topic,
            "interview_questions": self.interview_questions,
            "selected_agents": self.selected_agents,
            "interviews": [i.to_dict() for i in self.interviews],
            "selection_reasoning": self.selection_reasoning,
            "summary": self.summary,
            "total_agents": self.total_agents,
            "interviewed_count": self.interviewed_count,
            **({"simulation_id": self.simulation_id} if self.simulation_id else {}),
        }

    def to_text(self) -> str:
        """Format interview transcripts and quotes for the model and replay viewer."""
        text_parts = [
            "## Interview Report",
            f"**Interview topic:** {self.interview_topic}",
            f"**Agents interviewed:** {self.interviewed_count} / {self.total_agents}",
            "\n### Interviewee selection",
            self.selection_reasoning or "(Selected automatically)",
            "\n---",
            "\n### Interview transcripts",
        ]

        if self.simulation_id:
            text_parts.insert(1, f"Source: live OASIS simulated agent interviews ({self.simulation_id})")

        if self.interviews:
            for i, interview in enumerate(self.interviews, 1):
                text_parts.append(f"\n#### Interview #{i}: {interview.agent_name}")
                text_parts.append(interview.to_text())
                text_parts.append("\n---")
        else:
            text_parts.append("(No interviews available)\n\n---")

        text_parts.append("\n### Interview summary")
        text_parts.append(self.summary or "(No summary available)")

        return "\n".join(text_parts)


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


class GraphitiReportTools:
    """Read report evidence from one project and interview its simulation agents."""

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
        historical = [
            edge for edge in edges if edge.metadata["evidence_status"] in {"expired", "invalidated"}
        ] if include_expired else []
        nodes = [_node_info(node) for node in matches.nodes]
        selected = active + historical
        return PanoramaResult(
            query=query, all_nodes=nodes, all_edges=selected,
            active_facts=[edge.fact for edge in active if edge.fact],
            historical_facts=[edge.to_text(include_temporal=True) for edge in historical if edge.fact],
            total_nodes=len(nodes), total_edges=len(selected),
            active_count=len(active), historical_count=len(historical), graph_evidence=True,
        )

    @property
    def llm(self) -> LLMClient:
        """Initialize the model client when it is first needed."""
        if self._llm_client is None:
            self._llm_client = LLMClient()
        return self._llm_client

    def get_entities_by_type(
        self,
        graph_id: str,
        entity_type: str
    ) -> List[NodeInfo]:
        """Return graph entities with the requested label, such as Student or PublicFigure."""
        logger.info(t("console.fetchingEntitiesByType", type=entity_type))

        all_nodes = self.get_all_nodes(graph_id)

        filtered = []
        for node in all_nodes:
            if entity_type in node.labels:
                filtered.append(node)

        logger.info(t("console.foundEntitiesByType", count=len(filtered), type=entity_type))
        return filtered

    def get_entity_summary(
        self,
        graph_id: str,
        entity_name: str
    ) -> Dict[str, Any]:
        """Return a matching entity, its relevant facts, and incident edges."""
        logger.info(t("console.fetchingEntitySummary", name=entity_name))

        search_result = self.search_graph(
            graph_id=graph_id,
            query=entity_name,
            limit=20
        )

        all_nodes = self.get_all_nodes(graph_id)
        entity_node = None
        for node in all_nodes:
            if node.name.lower() == entity_name.lower():
                entity_node = node
                break

        related_edges = []
        if entity_node:
            related_edges = self.get_node_edges(graph_id, entity_node.uuid)

        return {
            "entity_name": entity_name,
            "entity_info": entity_node.to_dict() if entity_node else None,
            "related_facts": search_result.facts,
            "related_edges": [e.to_dict() for e in related_edges],
            "total_relations": len(related_edges)
        }

    def get_simulation_context(
        self,
        graph_id: str,
        simulation_requirement: str,
        limit: int = 30
    ) -> Dict[str, Any]:
        """Retrieve graph statistics, entities, and facts relevant to the simulation requirements."""
        logger.info(t("console.fetchingSimContext", requirement=simulation_requirement[:50]))

        search_result = self.search_graph(
            graph_id=graph_id,
            query=simulation_requirement,
            limit=limit
        )

        stats = self.get_graph_statistics(graph_id)

        all_nodes = self.get_all_nodes(graph_id)

        entities = []
        for node in all_nodes:
            custom_labels = [l for l in node.labels if l not in ["Entity", "Node"]]
            if custom_labels:
                entities.append({
                    "name": node.name,
                    "type": custom_labels[0],
                    "summary": node.summary
                })

        return {
            "simulation_requirement": simulation_requirement,
            "related_facts": search_result.facts,
            **({"evidence": [
                edge for edge in search_result.edges if edge.get("evidence_status") == "current" and edge.get("fact")
            ]} if search_result.graph_evidence else {}),
            "graph_statistics": stats,
            "entities": entities[:limit],
            "total_entities": len(entities)
        }


    def insight_forge(
        self,
        graph_id: str,
        query: str,
        simulation_requirement: str,
        report_context: str = "",
        max_sub_queries: int = 5
    ) -> InsightForgeResult:
        """
        Break the question into searchable subquestions and combine facts, entities, and
        relationship chains.
        """
        logger.info(t("console.insightForgeStart", query=query[:50]))

        result = InsightForgeResult(
            query=query,
            simulation_requirement=simulation_requirement,
            sub_queries=[]
        )

        sub_queries = self._generate_sub_queries(
            query=query,
            simulation_requirement=simulation_requirement,
            report_context=report_context,
            max_queries=max_sub_queries
        )
        result.sub_queries = sub_queries
        logger.info(t("console.generatedSubQueries", count=len(sub_queries)))

        all_facts = []
        all_edges = []
        seen_facts = set()

        for sub_query in sub_queries:
            search_result = self.search_graph(
                graph_id=graph_id,
                query=sub_query,
                limit=15,
                scope="edges"
            )

            for fact in search_result.facts:
                if fact not in seen_facts:
                    all_facts.append(fact)
                    seen_facts.add(fact)

            all_edges.extend(search_result.edges)

        main_search = self.search_graph(
            graph_id=graph_id,
            query=query,
            limit=20,
            scope="edges"
        )
        for fact in main_search.facts:
            if fact not in seen_facts:
                all_facts.append(fact)
                seen_facts.add(fact)

        if main_search.graph_evidence:
            result.evidence = list({
                edge["uuid"]: edge for edge in main_search.edges + all_edges
                if edge.get("evidence_status") == "current" and edge.get("fact")
            }.values())
            all_edges = result.evidence

        result.semantic_facts = all_facts
        result.total_facts = len(all_facts)

        entity_uuids = set()
        for edge_data in all_edges:
            if isinstance(edge_data, dict):
                source_uuid = edge_data.get('source_node_uuid', '')
                target_uuid = edge_data.get('target_node_uuid', '')
                if source_uuid:
                    entity_uuids.add(source_uuid)
                if target_uuid:
                    entity_uuids.add(target_uuid)

        entity_insights = []
        node_map = {}

        for uuid in list(entity_uuids):
            if not uuid:
                continue
            try:
                node = self.get_node_detail(uuid)
                if node:
                    node_map[uuid] = node
                    entity_type = next((l for l in node.labels if l not in ["Entity", "Node"]), "Entity")

                    related_facts = [
                        f for f in all_facts
                        if node.name.lower() in f.lower()
                    ]

                    entity_insights.append({
                        "uuid": node.uuid,
                        "name": node.name,
                        "type": entity_type,
                        "summary": node.summary,
                        "related_facts": related_facts  # Keep the original evidence intact.
                    })
            except Exception as e:
                if main_search.graph_evidence:
                    raise
                logger.debug(f"Could not retrieve node {uuid}: {e}")
                continue

        result.entity_insights = entity_insights
        result.total_entities = len(entity_insights)

        relationship_chains = []
        for edge_data in all_edges:
            if isinstance(edge_data, dict):
                source_uuid = edge_data.get('source_node_uuid', '')
                target_uuid = edge_data.get('target_node_uuid', '')
                relation_name = edge_data.get('name', '')

                source_name = node_map.get(source_uuid, NodeInfo('', '', [], '', {})).name or source_uuid[:8]
                target_name = node_map.get(target_uuid, NodeInfo('', '', [], '', {})).name or target_uuid[:8]

                chain = f"{source_name} --[{relation_name}]--> {target_name}"
                if chain not in relationship_chains:
                    relationship_chains.append(chain)

        result.relationship_chains = relationship_chains
        result.total_relationships = len(relationship_chains)

        logger.info(t("console.insightForgeComplete", facts=result.total_facts, entities=result.total_entities, relationships=result.total_relationships))
        return result

    def _generate_sub_queries(
        self,
        query: str,
        simulation_requirement: str,
        report_context: str = "",
        max_queries: int = 5
    ) -> List[str]:
        """Use the model to break a question into independently searchable subquestions."""
        system_prompt = """Break the question into independent, specific subquestions
about observable agent behavior or events. Cover different aspects of the scenario.
Write in English and return JSON: {"sub_queries": ["First question", "Second question"]}."""

        user_prompt = f"""Simulation conditions:
{simulation_requirement}

{f"Report context: {report_context[:500]}" if report_context else ""}

Break this question into {max_queries} subquestions and return them as JSON:
{query}"""

        try:
            response = self.llm.chat_json(
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt}
                ],
                temperature=0.3
            )

            sub_queries = response.get("sub_queries", [])
            return [str(sq) for sq in sub_queries[:max_queries]]

        except Exception as e:
            logger.warning(t("console.generateSubQueriesFailed", error=str(e)))
            # Fall back when the provider request fails.
            return [
                query,
                f"Main participants in: {query}",
                f"Causes and effects of: {query}",
                f"Timeline for: {query}"
            ][:max_queries]

    def interview_agents(
        self,
        simulation_id: str,
        interview_requirement: str,
        simulation_requirement: str = "",
        max_agents: int = 5,
        custom_questions: List[str] = None
    ) -> InterviewResult:
        """
        Interview selected agents from a running OASIS simulation on both platforms. Load profiles,
        select interviewees, generate questions unless provided, and summarize the responses.
        """
        if simulation_id != self.simulation_id or not self.simulation_id:
            raise ValueError("The requested interview does not match the report simulation.")

        from .simulation_runner import SimulationRunner

        logger.info(t("console.interviewAgentsStart", requirement=interview_requirement[:50]))

        result = InterviewResult(
            simulation_id=simulation_id,
            interview_topic=interview_requirement,
            interview_questions=custom_questions or []
        )

        profiles = self._load_agent_profiles(simulation_id)

        if not profiles:
            logger.warning(t("console.profilesNotFound", simId=simulation_id))
            result.summary = "No agent profiles are available for interviews."
            return result

        result.total_agents = len(profiles)
        logger.info(t("console.loadedProfiles", count=len(profiles)))

        selected_agents, selected_indices, selection_reasoning = self._select_agents_for_interview(
            profiles=profiles,
            interview_requirement=interview_requirement,
            simulation_requirement=simulation_requirement,
            max_agents=max_agents
        )

        result.selected_agents = selected_agents
        result.selection_reasoning = selection_reasoning
        logger.info(t("console.selectedAgentsForInterview", count=len(selected_agents), indices=selected_indices))

        if not result.interview_questions:
            result.interview_questions = self._generate_interview_questions(
                interview_requirement=interview_requirement,
                simulation_requirement=simulation_requirement,
                selected_agents=selected_agents
            )
            logger.info(t("console.generatedInterviewQuestions", count=len(result.interview_questions)))

        combined_prompt = "\n".join([f"{i+1}. {q}" for i, q in enumerate(result.interview_questions)])

        INTERVIEW_PROMPT_PREFIX = (
            "You are being interviewed. Draw on your profile, memories, and actions.\n"
            "Answer in English in plain text, without tool calls, JSON, or Markdown headings.\n"
            "Answer each question in order, starting with 'Question X:' where X is its number. "
            "Separate answers with a blank line and give two or more substantive sentences per answer. "
            "Preserve the original wording and language of direct quotations.\n\n"
        )

        optimized_prompt = f"{INTERVIEW_PROMPT_PREFIX}{combined_prompt}"

        try:
            # Omitting the platform interviews agents on both platforms.
            interviews_request = []
            for agent_idx in selected_indices:
                interviews_request.append({
                    "agent_id": agent_idx,
                    "prompt": optimized_prompt
                })

            logger.info(t("console.callingBatchInterviewApi", count=len(interviews_request)))

            api_result = SimulationRunner.interview_agents_batch(
                simulation_id=simulation_id,
                interviews=interviews_request,
                platform=None,  # Omitting the platform interviews agents on both platforms.
                timeout=180.0  # Interviews on both platforms need a longer timeout.
            )

            logger.info(t("console.interviewApiReturned", count=api_result.get('interviews_count', 0), success=api_result.get('success')))

            if not api_result.get("success", False):
                error_msg = api_result.get("error", "Unknown error")
                logger.warning(t("console.interviewApiReturnedFailure", error=error_msg))
                result.summary = f"The interview API returned an error: {error_msg}. Check that the OASIS simulation is running."
                return result

            api_data = api_result.get("result", {})
            results_dict = api_data.get("results", {}) if isinstance(api_data, dict) else {}

            for i, agent_idx in enumerate(selected_indices):
                agent = selected_agents[i]
                agent_name = agent.get("realname", agent.get("username", f"Agent_{agent_idx}"))
                agent_role = agent.get("profession", "Unknown")
                agent_bio = agent.get("bio", "")

                twitter_result = results_dict.get(f"twitter_{agent_idx}", {})
                reddit_result = results_dict.get(f"reddit_{agent_idx}", {})

                twitter_response = twitter_result.get("response", "")
                reddit_response = reddit_result.get("response", "")

                twitter_response = self._clean_tool_call_response(twitter_response)
                reddit_response = self._clean_tool_call_response(reddit_response)

                twitter_text = twitter_response if twitter_response else "(No response on this platform)"
                reddit_text = reddit_response if reddit_response else "(No response on this platform)"
                response_text = f"Twitter response:\n{twitter_text}\n\nReddit response:\n{reddit_text}"

                key_quotes = self._extract_interview_quotes(twitter_response, reddit_response)

                interview = AgentInterview(
                    agent_name=agent_name,
                    agent_role=agent_role,
                    agent_bio=agent_bio[:1000],
                    question=combined_prompt,
                    response=response_text,
                    key_quotes=key_quotes[:5]
                )
                result.interviews.append(interview)

            result.interviewed_count = len(result.interviews)

        except ValueError as e:
            logger.warning(t("console.interviewApiCallFailed", error=e))
            result.summary = f"The interview failed: {str(e)}. Check that the OASIS simulation is running."
            return result
        except Exception as e:
            logger.error(t("console.interviewApiCallException", error=e))
            import traceback
            logger.error(traceback.format_exc())
            result.summary = f"An error occurred during the interview: {str(e)}"
            return result

        if result.interviews:
            result.summary = self._generate_interview_summary(
                interviews=result.interviews,
                interview_requirement=interview_requirement
            )

        logger.info(t("console.interviewAgentsComplete", count=result.interviewed_count))
        return result

    @staticmethod
    def _extract_interview_quotes(*responses: str) -> List[str]:
        """Select excerpts without changing their text or punctuation."""
        excerpts = []
        for response in responses:
            # Earlier agents used the Chinese question marker.
            text = re.sub(r"^(?:Question\s+|问题)\d+[:：][ \t]*", "", response, flags=re.M | re.I)
            for candidate in re.split(r"(?<=[.!?。！？])\s+|\n+", text):
                quote = candidate.strip()
                if 20 <= len(quote) <= 150:
                    excerpts.append(quote)
        return sorted(excerpts, key=len, reverse=True)[:3]

    @staticmethod
    def _clean_tool_call_response(response: str) -> str:
        """Unwrap tool-call JSON when an agent used it to return its answer."""
        if not response or not response.strip().startswith('{'):
            return response
        text = response.strip()
        if 'tool_name' not in text[:80]:
            return response
        import re as _re
        try:
            data = json.loads(text)
            if isinstance(data, dict) and 'arguments' in data:
                for key in ('content', 'text', 'body', 'message', 'reply'):
                    if key in data['arguments']:
                        return str(data['arguments'][key])
        except (json.JSONDecodeError, KeyError, TypeError):
            match = _re.search(r'"content"\s*:\s*"((?:[^"\\]|\\.)*)"', text)
            if match:
                return match.group(1).replace('\\n', '\n').replace('\\"', '"')
        return response

    def _load_agent_profiles(self, simulation_id: str) -> List[Dict[str, Any]]:
        """Load profiles for the selected simulation."""
        import os
        import csv

        sim_dir = os.path.join(
            os.path.dirname(__file__),
            f'../../uploads/simulations/{simulation_id}'
        )

        profiles = []

        reddit_profile_path = os.path.join(sim_dir, "reddit_profiles.json")
        if os.path.exists(reddit_profile_path):
            try:
                with open(reddit_profile_path, 'r', encoding='utf-8') as f:
                    profiles = json.load(f)
                logger.info(t("console.loadedRedditProfiles", count=len(profiles)))
                return profiles
            except Exception as e:
                logger.warning(t("console.readRedditProfilesFailed", error=e))

        twitter_profile_path = os.path.join(sim_dir, "twitter_profiles.csv")
        if os.path.exists(twitter_profile_path):
            try:
                with open(twitter_profile_path, 'r', encoding='utf-8') as f:
                    reader = csv.DictReader(f)
                    for row in reader:
                        profiles.append({
                            "realname": row.get("name", ""),
                            "username": row.get("username", ""),
                            "bio": row.get("description", ""),
                            "persona": row.get("user_char", ""),
                            "profession": "Unknown"
                        })
                logger.info(t("console.loadedTwitterProfiles", count=len(profiles)))
                return profiles
            except Exception as e:
                logger.warning(t("console.readTwitterProfilesFailed", error=e))

        return profiles

    def _select_agents_for_interview(
        self,
        profiles: List[Dict[str, Any]],
        interview_requirement: str,
        simulation_requirement: str,
        max_agents: int
    ) -> tuple:
        """Select interviewees and return their profiles, dispatch indices, and rationale."""

        agent_summaries = []
        for i, profile in enumerate(profiles):
            summary = {
                "index": i,
                "name": profile.get("realname", profile.get("username", f"Agent_{i}")),
                "profession": profile.get("profession", "Unknown"),
                "bio": profile.get("bio", "")[:200],
                "interested_topics": profile.get("interested_topics", [])
            }
            agent_summaries.append(summary)

        system_prompt = """Select agents with relevant profiles, distinctive
perspectives, and direct involvement. Include a range of views, such as supporters,
opponents, neutral observers, and experts. Explain your selection in English.
Return JSON with "selected_indices" (an array of agent indices) and "reasoning"
(a string explaining the selection)."""

        user_prompt = f"""Interview goal:
{interview_requirement}

Simulation conditions:
{simulation_requirement or "Not provided"}

Available agents ({len(agent_summaries)}):
{json.dumps(agent_summaries, ensure_ascii=False, indent=2)}

Select up to {max_agents} agents and explain your selection."""

        try:
            response = self.llm.chat_json(
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt}
                ],
                temperature=0.3
            )

            selected_indices = response.get("selected_indices", [])[:max_agents]
            reasoning = response.get("reasoning", "Selected automatically based on relevance")

            selected_agents = []
            valid_indices = []
            for idx in selected_indices:
                if 0 <= idx < len(profiles):
                    selected_agents.append(profiles[idx])
                    valid_indices.append(idx)

            return selected_agents, valid_indices, reasoning

        except Exception as e:
            logger.warning(t("console.llmSelectAgentFailed", error=e))
            # Fall back when the provider request fails.
            selected = profiles[:max_agents]
            indices = list(range(min(max_agents, len(profiles))))
            return selected, indices, "Selected using the default strategy"

    def _generate_interview_questions(
        self,
        interview_requirement: str,
        simulation_requirement: str,
        selected_agents: List[Dict[str, Any]]
    ) -> List[str]:
        """Generate open-ended questions tailored to the interview goal and selected roles."""

        agent_roles = [a.get("profession", "Unknown") for a in selected_agents]

        system_prompt = """Write 3 to 5 concise, open-ended interview questions in
English. Ask about facts, opinions, and experiences and invite different perspectives.
Ask each question directly without a preamble.
Return JSON: {"questions": ["First question", "Second question"]}."""

        user_prompt = f"""Interview goal: {interview_requirement}

Simulation conditions: {simulation_requirement or "Not provided"}

Interviewee roles: {', '.join(agent_roles)}

Write 3 to 5 questions."""

        try:
            response = self.llm.chat_json(
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt}
                ],
                temperature=0.5
            )

            return response.get("questions", [f"What is your view on {interview_requirement}?"])

        except Exception as e:
            logger.warning(t("console.generateInterviewQuestionsFailed", error=e))
            return [
                f"What is your perspective on {interview_requirement}?",
                "How does this affect you or the group you represent?",
                "How do you think this could be addressed?"
            ]

    def _generate_interview_summary(
        self,
        interviews: List[AgentInterview],
        interview_requirement: str
    ) -> str:
        """Summarize the responses across platforms."""

        if not interviews:
            return "No interviews were completed."

        interview_texts = []
        for interview in interviews:
            interview_texts.append(f"{interview.agent_name} ({interview.agent_role})\n{interview.response[:500]}")

        system_prompt = """Write a neutral interview summary in English, up to
1,000 characters. Explain the main views, areas of agreement, and disagreements.
Quote interviewees verbatim in their original language, inside double quotation marks.
Use plain paragraphs separated by blank lines. You may use bold text for emphasis.
Omit Markdown headings and dividers."""

        interview_text = "\n\n".join(interview_texts)
        user_prompt = f"""Interview topic: {interview_requirement}

Interview responses:
{interview_text}

Summarize the interviews."""

        try:
            summary = self.llm.chat(
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt}
                ],
                temperature=0.3,
                max_tokens=800
            )
            return summary

        except Exception as e:
            logger.warning(t("console.generateInterviewSummaryFailed", error=e))
            # Fall back when the provider request fails.
            return f"Interviewees ({len(interviews)}): " + ", ".join([i.agent_name for i in interviews])
