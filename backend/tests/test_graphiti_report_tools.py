from types import SimpleNamespace

import pytest

from app.services.entity_reader import EntityNode
from app.services.oasis_profile_generator import OasisProfileGenerator
from app.services.graph.client import GraphServiceError
from app.services.graph.reads import ProjectGraphReads
from app.services.graphiti_report_tools import GraphitiReportTools
from app.services.simulation_runner import SimulationRunner


GRAPH_ID = "local_north"
QUESTION = "Who made an alliance?"
NODES = [
    {"uuid": "a", "name": "Ada", "labels": ["Entity", "Person"], "summary": "Researcher", "attributes": {}},
    {"uuid": "b", "name": "Observatory", "labels": ["Entity", "Organization"], "summary": "", "attributes": {}},
]


def edge(uuid, fact, **dates):
    return dict({
        "uuid": uuid, "name": "COLLABORATES_WITH", "fact_type": "COLLABORATES_WITH",
        "fact": fact, "source_node_uuid": "a", "target_node_uuid": "b",
        "source_node_name": "Ada", "target_node_name": "Observatory", "episodes": ["document-episode"],
        "created_at": "2000-01-03T00:00:00Z", "valid_at": "2000-01-01T00:00:00Z",
        "invalid_at": None, "expired_at": None,
    }, **dates)


EDGES = [
    edge("current", "Ada partners with the Observatory."),
    edge("invalidated", "Ada advised the Observatory.", invalid_at="2001-01-01T00:00:00Z",
         expired_at="2001-01-02T00:00:00Z"),
    edge("expired", "Ada reviewed the old Observatory plan.", expired_at="2002-01-01T00:00:00Z"),
    edge("future", "Ada will lead the Observatory.", valid_at="2199-01-01T00:00:00Z"),
]


class Transport:
    graph_id = GRAPH_ID

    def __init__(self):
        self.operations = []
        self.failure = None
        self.search_edges = EDGES

    def read(self, operation, payload):
        self.operations.append((operation, payload))
        if self.failure:
            raise self.failure
        if operation == "search_hybrid":
            return {"edges": self.search_edges, "nodes": NODES if payload["scope"] == "both" else []}
        if operation == "search":
            return {"edges": [EDGES[1]], "nodes": []}
        if operation == "statistics":
            return {"total_nodes": 2, "total_edges": 4, "entity_types": {"Person": 1}, "relation_types": {}}
        if operation == "list_nodes":
            cursor = payload["cursor"]
            return {"nodes": NODES[:1] if cursor is None else NODES[1:], "next_cursor": "a" if cursor is None else None}
        if operation == "get_node":
            return {"node": next(node for node in NODES if node["uuid"] == payload["uuid"])}
        if operation == "neighborhood":
            cursor = payload["cursor"]
            return {
                "node": NODES[0], "nodes": NODES[1:], "edges": EDGES[:1] if cursor is None else EDGES[1:],
                "next_cursor": "current" if cursor is None else None,
            }
        raise AssertionError(operation)


@pytest.fixture
def subject():
    transport = Transport()
    tools = GraphitiReportTools(
        ProjectGraphReads(transport), simulation_id="sim_north",
        llm_client=SimpleNamespace(chat_json=lambda **_: {"sub_queries": []}),
    )
    return tools, transport


def test_quick_panorama_and_insight_keep_evidence_metadata(subject):
    tools, transport = subject
    quick = tools.quick_search(GRAPH_ID, QUESTION)
    assert quick.facts == [EDGES[0]["fact"]]
    assert EDGES[1]["fact"] not in quick.to_text()
    assert quick.to_text().startswith(f"Search query: {QUESTION}\nRelevant results:")
    assert "document-episode" in quick.to_text()
    assert transport.operations[0] == ("search_hybrid", {"query": QUESTION, "scope": "edges", "limit": 10})
    assert {edge["evidence_status"] for edge in quick.edges} == {"current", "invalidated", "expired", "future"}

    panorama = tools.panorama_search(GRAPH_ID, QUESTION)
    text = panorama.to_text()
    assert "### Statistics" in text and "Total nodes: 2" in text
    assert EDGES[0]["fact"] in text
    assert "Invalidated graph facts" in text and EDGES[1]["fact"] in text
    assert "Expired graph facts" in text and EDGES[2]["fact"] in text
    assert EDGES[3]["fact"] not in text
    assert not tools.panorama_search(GRAPH_ID, QUESTION, include_expired=False).historical_facts

    insight = tools.insight_forge(GRAPH_ID, QUESTION, QUESTION)
    assert insight.evidence == [quick.edges[0]]
    assert {node["name"] for node in insight.entity_insights} == {"Ada", "Observatory"}
    assert insight.relationship_chains == ["Ada --[COLLABORATES_WITH]--> Observatory"]
    assert "### Key entities" in insight.to_text()
    assert EDGES[1]["fact"] not in insight.to_text()

    historical = tools.quick_search(GRAPH_ID, "advised", as_of="2000-12-01T00:00:00Z")
    assert historical.facts == [EDGES[1]["fact"]]
    assert "Business validity at 2000-12-01T00:00:00Z" in historical.to_text()
    assert transport.operations[-1][0] == "search"


def test_statistics_paginated_entities_and_neighborhood(subject):
    tools, _ = subject
    stats = tools.get_graph_statistics(GRAPH_ID)
    assert stats["graph_id"] == GRAPH_ID and stats["total_edges"] == 4
    assert [node.name for node in tools.get_entities_by_type(GRAPH_ID, "Organization")] == ["Observatory"]
    summary = tools.get_entity_summary(GRAPH_ID, "ada")
    assert summary["entity_info"]["uuid"] == "a"
    assert summary["total_relations"] == 4
    assert summary["related_facts"] == [EDGES[0]["fact"]]
    assert summary["related_edges"][3]["evidence_status"] == "future"


def test_project_scope_absence_and_provider_failure(subject):
    tools, transport = subject
    with pytest.raises(GraphServiceError, match="does not match"):
        tools.quick_search("local_south", QUESTION)
    assert not transport.operations
    transport.search_edges = []
    empty = tools.quick_search(GRAPH_ID, QUESTION)
    assert empty.facts == [] and "No matching facts" in empty.to_text()
    error = GraphServiceError("Graph request timed out", code="graph_timeout")
    transport.failure = error
    with pytest.raises(GraphServiceError) as failure:
        tools.quick_search(GRAPH_ID, QUESTION)
    assert failure.value is error


def test_interview_uses_the_bound_live_simulation(subject, monkeypatch):
    tools, _ = subject
    profiles = [{"realname": "Ada", "username": "ada"}]
    monkeypatch.setattr(tools, "_load_agent_profiles", lambda _id: profiles)
    monkeypatch.setattr(tools, "_select_agents_for_interview", lambda **_: (profiles, [0], "Relevant"))
    monkeypatch.setattr(tools, "_generate_interview_summary", lambda **_: "Summary")
    calls = []
    quote = 'We called it "a shared observatory" from the start.'
    original = "我们将继续共同研究这个问题，并在下周公布首批观测结果。"

    def interview(**request):
        calls.append(request)
        return {
            "success": True,
            "result": {"results": {"twitter_0": {"response": f"Question 1: {quote}{chr(10)}{original}"}, "reddit_0": {}}},
        }

    monkeypatch.setattr(SimulationRunner, "interview_agents_batch", interview)
    with pytest.raises(ValueError, match="does not match"):
        tools.interview_agents("sim_south", QUESTION)
    result = tools.interview_agents("sim_north", QUESTION, custom_questions=[QUESTION])
    assert len(calls) == 1
    assert calls[0]["simulation_id"] == "sim_north" and calls[0]["platform"] is None
    assert calls[0]["interviews"][0]["agent_id"] == 0
    assert result.to_dict()["simulation_id"] == "sim_north"
    assert "Question X:" in calls[0]["interviews"][0]["prompt"]
    assert "Answer in English" in calls[0]["interviews"][0]["prompt"]
    assert set(result.interviews[0].key_quotes) == {quote, original}
    assert f'> "{quote}"' in result.to_text()
    assert f'> "{original}"' in result.to_text()
    assert "Reddit response:\n(No response on this platform)" in result.to_text()
    assert "live OASIS simulated" in result.to_text()


@pytest.mark.parametrize("include_expired, historical", [(True, 2), (False, 0)])
def test_panorama_counts_only_returned_history(subject, include_expired, historical):
    tools, _ = subject
    result = tools.panorama_search(GRAPH_ID, QUESTION, include_expired=include_expired).to_dict()
    assert result["historical_count"] == len(result["historical_facts"]) == historical
    assert result["active_count"] == 1
    assert result["total_edges"] == result["active_count"] + historical


def test_report_search_normalizes_and_caps_query(subject):
    tools, transport = subject
    query = " Ada  " * 1000
    tools.quick_search(GRAPH_ID, query, limit=1000)
    assert transport.operations == [("search_hybrid", {
        "query": " ".join(query.split())[:1024], "scope": "edges", "limit": 500,
    })]


def test_profile_search_normalizes_and_caps_query(subject):
    _, transport = subject
    entity = EntityNode(uuid="a", name=" Ada  " * 1000, labels=["Person"], summary="", attributes={})
    generator = OasisProfileGenerator(api_key="fixture-key", graph_reads=ProjectGraphReads(transport))
    context = generator._search_graph_for_entity(entity)
    [(operation, payload)] = transport.operations
    assert operation == "search_hybrid" and payload["limit"] == 30
    assert len(payload["query"]) == 1024
    assert "  " not in payload["query"]
    assert EDGES[0]["fact"] in context["facts"]

def test_interview_tools_report_missing_profiles_and_provider_errors_in_english(subject, monkeypatch):
    tools, _ = subject
    monkeypatch.setattr(tools, "_load_agent_profiles", lambda _id: [])
    no_profiles = tools.interview_agents("sim_north", QUESTION)
    assert "(No interviews available)" in no_profiles.to_text()
    assert no_profiles.summary == "No agent profiles are available for interviews."

    profiles = [{"realname": "Ada", "username": "ada"}]
    monkeypatch.setattr(tools, "_load_agent_profiles", lambda _id: profiles)
    monkeypatch.setattr(tools, "_select_agents_for_interview", lambda **_: (profiles, [0], "Relevant"))
    monkeypatch.setattr(
        SimulationRunner, "interview_agents_batch",
        lambda **_: {"success": False, "error": "Provider unavailable"},
    )
    failed = tools.interview_agents("sim_north", QUESTION, custom_questions=[QUESTION])
    assert failed.summary == (
        "The interview API returned an error: Provider unavailable. Check that the OASIS simulation is running."
    )
    assert failed.interviews == []
