from unittest.mock import Mock

import pytest

from app.services.graph.client import GraphServiceError, ProjectGraphClient
from app.services.graph.reads import ProjectGraphReads


def test_graph_data_follows_short_and_empty_pages_and_enriches_endpoints():
    client = Mock(spec=ProjectGraphClient, graph_id="my-graph")
    client.read.side_effect = [
        {"nodes": [{"uuid": "a", "name": "A"}], "next_cursor": "opaque-1"},
        {"nodes": [], "next_cursor": "opaque-2"},
        {"nodes": [{"uuid": "b", "name": "B"}], "next_cursor": None},
        {"edges": [{"uuid": "ab", "source_node_uuid": "a", "target_node_uuid": "b"}], "next_cursor": None},
    ]
    graph = ProjectGraphReads(client).graph_data()
    assert graph["graph_id"] == "my-graph"
    assert graph["node_count"] == 2
    assert graph["edge_count"] == 1
    assert graph["edges"][0]["source_node_name"] == "A"
    assert graph["edges"][0]["target_node_name"] == "B"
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
