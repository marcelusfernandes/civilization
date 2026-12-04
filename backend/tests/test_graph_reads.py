import json
from pathlib import Path
from unittest.mock import Mock

import pytest

from app.services.graph.client import GraphServiceError, ProjectGraphClient
from app.services.graph.entity_reader import GraphEntityReader
from app.services.graph.reads import ProjectGraphReads


def test_graph_data_follows_short_and_empty_pages_and_enriches_endpoints():
    client = Mock(spec=ProjectGraphClient, graph_id="my-graph")
    client.read.side_effect = [
        {"nodes": [{"uuid": "a", "name": "A"}], "next_cursor": "opaque-1"},
        {"nodes": [], "next_cursor": "opaque-2"},
        {"nodes": [{"uuid": "b", "name": "B"}], "next_cursor": None},
        {"edges": [{"uuid": "ab", "source_node_uuid": "a", "target_node_uuid": "b"}], "next_cursor": None},
    ]
    graph = ProjectGraphReads(client, page_size=2).graph_data()
    assert graph["graph_id"] == "my-graph"
    assert graph["node_count"] == 2
    assert graph["edge_count"] == 1
    assert graph["edges"][0]["source_node_name"] == "A"
    assert graph["edges"][0]["target_node_name"] == "B"
    assert [args[1]["limit"] for args, _ in client.read.call_args_list] == [2] * 4
    assert [args[1]["cursor"] for args, _ in client.read.call_args_list] == [None, "opaque-1", "opaque-2", None]


def test_read_errors_preserve_missing_object_and_transient_distinction():
    client = Mock(spec=ProjectGraphClient)
    reads = ProjectGraphReads(client)
    client.read.side_effect = GraphServiceError("missing", code="node_not_found", status=404)
    assert reads.get_node("foreign") is None
    assert reads.neighborhood("foreign") is None

    for status, code in [(404, "graph_not_found"), (502, "graph_operation_failed"), (504, "graph_timeout")]:
        client.read.side_effect = GraphServiceError("failed", code=code, status=status)
        with pytest.raises(GraphServiceError, match="failed") as caught:
            reads.get_node("requested")
        assert caught.value.code == code


def test_pagination_refuses_repeated_continuation():
    client = Mock(spec=ProjectGraphClient)
    client.read.return_value = {"nodes": [], "next_cursor": "same"}
    with pytest.raises(GraphServiceError, match="did not advance"):
        ProjectGraphReads(client).list_nodes()
    assert client.read.call_count == 2



def test_simulation_entity_reader_filters_after_following_all_pages():
    fixture = Path(__file__).with_name("fixtures") / "graph_contracts.json"
    graph = json.loads(fixture.read_text(encoding="utf-8"))["graph"]
    mira, lumen, kite = graph["nodes"]
    employment, builds = graph["edges"]
    client = Mock(spec=ProjectGraphClient, graph_id=graph["graph_id"])
    client.read.side_effect = [
        {"nodes": [mira], "next_cursor": "more-nodes"},
        {"nodes": [lumen, kite], "next_cursor": None},
        {"edges": [employment], "next_cursor": "more-edges"},
        {"edges": [builds], "next_cursor": None},
    ]
    reader = GraphEntityReader(ProjectGraphReads(client))
    selection = reader.filter_defined_entities(graph["graph_id"], ["Organization", "Node"])
    assert selection.total_count == 3 and selection.filtered_count == 1
    assert selection.entity_types == {"Organization"}
    (organization,) = selection.entities
    assert organization.attributes == lumen["attributes"]
    assert organization.related_edges == [
        {"direction": "incoming", "edge_name": employment["name"], "fact": employment["fact"],
         "source_node_uuid": mira["uuid"]},
        {"direction": "outgoing", "edge_name": builds["name"], "fact": builds["fact"],
         "target_node_uuid": kite["uuid"]},
    ]
    assert {node["uuid"] for node in organization.related_nodes} == {mira["uuid"], kite["uuid"]}
    with pytest.raises(GraphServiceError, match="does not match"):
        reader.get_all_nodes("foreign-graph")


@pytest.mark.parametrize("status", [401, 403])
def test_neighborhood_and_edge_reads_preserve_access_errors(status):
    client = Mock(spec=ProjectGraphClient, graph_id="local_test")
    reader = GraphEntityReader(ProjectGraphReads(client))
    error = GraphServiceError("Access denied", code="unauthorized", status=status)
    client.read.side_effect = error
    with pytest.raises(GraphServiceError) as neighborhood:
        reader.get_entity_with_context(client.graph_id, "entity")
    with pytest.raises(GraphServiceError) as edges:
        reader.get_all_edges(client.graph_id)
    assert neighborhood.value is edges.value is error
