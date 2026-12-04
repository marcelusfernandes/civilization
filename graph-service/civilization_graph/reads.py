"""Project-scoped Neo4j reads for the private graph service."""

from collections import Counter
from datetime import datetime
from functools import wraps
import re

from graphiti_core.search.search_config_recipes import COMBINED_HYBRID_SEARCH_RRF
from neo4j.time import Date, DateTime, Duration, Time

from .project_state import project_lock
from .protocol import Operation, OperationError
from .runtime import ProjectGraph


_NODE = "MATCH (n:Entity {group_id: $group}) WHERE n.uuid IS NOT NULL"
_EDGE = """
MATCH (a:Entity {group_id: $group})-[e:RELATES_TO {group_id: $group}]->(b:Entity {group_id: $group})
WHERE e.uuid IS NOT NULL AND a.uuid IS NOT NULL AND b.uuid IS NOT NULL
"""
_NODE_FIELDS = "n AS node"
_EDGE_FIELDS = "e AS edge, a.uuid AS source_uuid, b.uuid AS target_uuid, a.name AS source_name, b.name AS target_name"
# Collapse duplicate UUIDs before LIMIT, choosing a consistent physical record.
_DISTINCT_NODES = """
WITH n ORDER BY elementId(n)
WITH n.uuid AS uuid, head(collect(n)) AS n
"""
_DISTINCT_EDGES = """
WITH a, e, b ORDER BY elementId(e)
WITH e.uuid AS uuid, head(collect([a, e, b])) AS row
WITH uuid, row[0] AS a, row[1] AS e, row[2] AS b
"""
_NEXT_PAGE = "ORDER BY uuid LIMIT $take"
_NODE_RESERVED = {"uuid", "group_id", "name", "summary", "created_at", "name_embedding", "labels"}
_EDGE_RESERVED = {
    "uuid", "group_id", "name", "fact", "fact_embedding", "created_at", "valid_at", "invalid_at",
    "expired_at", "reference_time", "episodes", "source_node_uuid", "target_node_uuid",
}
_GENERIC_LABELS = {"Entity", "Node"}


async def _query(project: ProjectGraph, cypher: str, **params):
    rows, _, _ = await project.graph.driver.execute_query(
        cypher, params=dict(params, group=project.group_id), routing_="r"
    )
    return rows


def _existing_graph(operation: Operation) -> Operation:
    @wraps(operation)
    async def run(project, payload):
        async with project_lock(project):
            rows = await _query(project, """
                MATCH (:CivilizationGraph {group_id: $group}) RETURN 1 LIMIT 1
            """)
            if not rows:
                raise OperationError(404, "graph_not_found")
            return await operation(project, payload)
    return run


def _string(payload, field, maximum=256):
    value = payload.get(field)
    if (
        not isinstance(value, str) or not value.strip() or len(value) > maximum
        or any(ord(ch) < 32 or 0xD800 <= ord(ch) <= 0xDFFF for ch in value)
    ):
        raise OperationError(400, "invalid_" + field)
    return value


def _limit(payload, default):
    limit = payload.get("limit", default)
    if type(limit) is not int or not 1 <= limit <= 500:
        raise OperationError(400, "invalid_limit")
    return limit


def _page_parameters(payload):
    cursor = None if payload.get("cursor") is None else _string(payload, "cursor")
    return _limit(payload, 100), cursor


def _page(rows, limit, serialize, key):
    return {
        key: [serialize(row) for row in rows[:limit]],
        "next_cursor": rows[limit - 1]["uuid"] if len(rows) > limit else None,
    }


def _json_property(value):
    if isinstance(value, (DateTime, Time)) and value.nanosecond % 1000:
        return value.iso_format()
    if isinstance(value, (DateTime, Date, Time)):
        return value.to_native().isoformat()
    if isinstance(value, Duration):
        return value.iso_format()
    if isinstance(value, (list, tuple)):
        return [_json_property(item) for item in value]
    return value


def _attributes(properties, reserved):
    return {key: _json_property(value) for key, value in properties.items() if key not in reserved}


def _node(row):
    node = row["node"]
    return {
        "uuid": node["uuid"],
        "name": node.get("name", ""),
        "labels": sorted(node.labels),
        "summary": node.get("summary", ""),
        "attributes": _attributes(node, _NODE_RESERVED),
        "created_at": _json_property(node.get("created_at")),
    }


def _edge(row, *, names=False):
    edge = row["edge"]
    name = edge.get("name", "")
    return {
        "uuid": edge["uuid"],
        "name": name,
        "fact_type": name,
        "fact": edge.get("fact", ""),
        "source_node_uuid": row["source_uuid"],
        "target_node_uuid": row["target_uuid"],
        "source_node_name": row["source_name"] if names else None,
        "target_node_name": row["target_name"] if names else None,
        "attributes": _attributes(edge, _EDGE_RESERVED),
        "created_at": _json_property(edge.get("created_at")),
        "valid_at": _json_property(edge.get("valid_at")),
        "invalid_at": _json_property(edge.get("invalid_at")),
        "expired_at": _json_property(edge.get("expired_at")),
        "episodes": edge.get("episodes", []),
    }


@_existing_graph
async def list_nodes(project, payload):
    """Return a page of nodes and a continuation UUID, or null at exhaustion."""
    limit, cursor = _page_parameters(payload)
    rows = await _query(project, f"""
        {_NODE} AND ($cursor IS NULL OR n.uuid > $cursor)
        {_DISTINCT_NODES}
        RETURN uuid, {_NODE_FIELDS} {_NEXT_PAGE}
    """, cursor=cursor, take=limit + 1)
    return _page(rows, limit, _node, "nodes")


@_existing_graph
async def list_edges(project, payload):
    """Return a page of unique directed facts with endpoint names unset."""
    limit, cursor = _page_parameters(payload)
    rows = await _query(project, f"""
        {_EDGE} AND ($cursor IS NULL OR e.uuid > $cursor)
        {_DISTINCT_EDGES}
        RETURN uuid, {_EDGE_FIELDS} {_NEXT_PAGE}
    """, cursor=cursor, take=limit + 1)
    return _page(rows, limit, _edge, "edges")


async def _find_node(project, uuid):
    rows = await _query(project, f"""
        {_NODE} AND n.uuid = $uuid RETURN {_NODE_FIELDS} ORDER BY elementId(n) LIMIT 1
    """, uuid=uuid)
    if not rows:
        raise OperationError(404, "node_not_found")
    return _node(rows[0])


@_existing_graph
async def get_node(project, payload):
    """Return one scoped node under the node key, or a 404."""
    return {"node": await _find_node(project, _string(payload, "uuid"))}


@_existing_graph
async def get_edge(project, payload):
    """Return one scoped fact and its endpoint names under the edge key, or a 404."""
    rows = await _query(project, f"""
        {_EDGE} AND e.uuid = $uuid
        RETURN {_EDGE_FIELDS} ORDER BY elementId(e) LIMIT 1
    """, uuid=_string(payload, "uuid"))
    if not rows:
        raise OperationError(404, "edge_not_found")
    return {"edge": _edge(rows[0], names=True)}


@_existing_graph
async def neighborhood(project, payload):
    """Page a node's incident facts and other endpoints, preserving edge direction."""
    uuid = _string(payload, "uuid")
    node = await _find_node(project, uuid)
    limit, cursor = _page_parameters(payload)
    rows = await _query(project, f"""
        {_EDGE} AND (a.uuid = $node_uuid OR b.uuid = $node_uuid)
        AND ($cursor IS NULL OR e.uuid > $cursor)
        {_DISTINCT_EDGES}
        RETURN uuid, {_EDGE_FIELDS}, CASE WHEN a.uuid = $node_uuid THEN b ELSE a END AS node
        {_NEXT_PAGE}
    """, node_uuid=uuid, cursor=cursor, take=limit + 1)
    result = _page(rows, limit, lambda row: _edge(row, names=True), "edges")
    neighbors = {row["node"]["uuid"]: _node(row) for row in rows[:limit]}
    neighbors.pop(uuid, None)
    return dict(result, node=node, nodes=list(neighbors.values()))


def _as_of(payload):
    if payload.get("as_of") is None:
        return None
    try:
        value = datetime.fromisoformat(_string(payload, "as_of"))
        if value.utcoffset() is not None:
            return value
    except ValueError:
        pass
    raise OperationError(400, "invalid_as_of")


def _fulltext(group_id, fields, terms):
    # Terms contain only Unicode word characters. Field names and group IDs are server-owned.
    clauses = " OR ".join(f'{field}:"{term}"' for term in terms for field in fields)
    return f'group_id:"{group_id}" AND ({clauses})'


@_existing_graph
async def search(project, payload):
    """Return ranked nodes and/or facts; optionally filter facts by business time."""
    terms = list(dict.fromkeys(re.findall(r"\w+", _string(payload, "query", 1024))))
    scope = payload.get("scope", "both")
    if scope not in ("nodes", "edges", "both"):
        raise OperationError(400, "invalid_scope")
    limit = _limit(payload, 20)
    as_of = _as_of(payload)
    result = {"nodes": [], "edges": []}
    if not terms:
        return result
    if scope in ("nodes", "both"):
        rows = await _query(project, f"""
            CALL db.index.fulltext.queryNodes('node_name_and_summary', $search) YIELD node AS n, score
            WHERE n.group_id = $group AND n.uuid IS NOT NULL
            WITH n, score ORDER BY score DESC, elementId(n)
            WITH n.uuid AS uuid, head(collect(n)) AS n, max(score) AS score
            RETURN {_NODE_FIELDS} ORDER BY score DESC, uuid LIMIT $limit
        """, search=_fulltext(project.group_id, ("name", "summary"), terms), limit=limit)
        result["nodes"] = [_node(row) for row in rows]
    if scope in ("edges", "both"):
        rows = await _query(project, f"""
            CALL db.index.fulltext.queryRelationships('edge_name_and_fact', $search) YIELD relationship AS e, score
            WITH e, score, startNode(e) AS a, endNode(e) AS b
            WHERE e.group_id = $group AND a.group_id = $group AND b.group_id = $group
              AND a:Entity AND b:Entity AND e.uuid IS NOT NULL
              AND a.uuid IS NOT NULL AND b.uuid IS NOT NULL
              AND ($as_of IS NULL OR (
                  (e.valid_at IS NULL OR e.valid_at <= $as_of)
                  AND (e.invalid_at IS NULL OR $as_of < e.invalid_at)
              ))
            WITH a, e, b, score ORDER BY score DESC, elementId(e)
            WITH e.uuid AS uuid, head(collect([a, e, b])) AS row, max(score) AS score
            WITH uuid, row[0] AS a, row[1] AS e, row[2] AS b, score
            RETURN {_EDGE_FIELDS} ORDER BY score DESC, uuid LIMIT $limit
        """, search=_fulltext(project.group_id, ("name", "fact"), terms), limit=limit, as_of=as_of)
        result["edges"] = [_edge(row, names=True) for row in rows]
    return result


@_existing_graph
async def search_hybrid(project, payload):
    """Rank project nodes and facts using Graphiti BM25 and cosine similarity."""
    query = _string(payload, "query", 1024)
    scope = payload.get("scope", "both")
    if scope not in ("nodes", "edges", "both"):
        raise OperationError(400, "invalid_scope")
    config = COMBINED_HYBRID_SEARCH_RRF.model_copy(deep=True)
    config.limit = _limit(payload, 20)
    config.community_config = None
    config.episode_config = None
    if scope == "nodes":
        config.edge_config = None
    if scope == "edges":
        config.node_config = None
    matches = await project.graph.search_(query, config=config, group_ids=[project.group_id])

    # Reapply the scoped read rules to physical records, including both edge endpoints.
    # Graphiti applies group_ids to the relationship, but corrupt attachments can
    # still connect a foreign entity. Hydration also preserves the public read shape.
    ranked_nodes = [node.uuid for node in matches.nodes if node.group_id == project.group_id]
    ranked_edges = [edge.uuid for edge in matches.edges if edge.group_id == project.group_id]
    result = {"nodes": [], "edges": []}
    if ranked_nodes:
        rows = await _query(project, f"""
            {_NODE} AND n.uuid IN $ranked
            {_DISTINCT_NODES}
            RETURN uuid, {_NODE_FIELDS}
        """, ranked=ranked_nodes)
        nodes = {row["uuid"]: _node(row) for row in rows}
        result["nodes"] = [nodes[uuid] for uuid in dict.fromkeys(ranked_nodes) if uuid in nodes]
    if ranked_edges:
        rows = await _query(project, f"""
            {_EDGE} AND e.uuid IN $ranked
            {_DISTINCT_EDGES}
            RETURN uuid, {_EDGE_FIELDS}
        """, ranked=ranked_edges)
        edges = {row["uuid"]: _edge(row, names=True) for row in rows}
        result["edges"] = [edges[uuid] for uuid in dict.fromkeys(ranked_edges) if uuid in edges]
    return result


@_existing_graph
async def statistics(project, _payload):
    """Return unique node/edge counts and distributions by ontology type."""
    node_counts = await _query(project, f"""
        {_NODE}
        {_DISTINCT_NODES}
        RETURN labels(n) AS labels, count(*) AS count
    """)
    edge_counts = await _query(project, f"""
        {_EDGE}
        {_DISTINCT_EDGES}
        RETURN coalesce(e.name, '') AS name, count(*) AS count
    """)
    entity_types = Counter()
    for row in node_counts:
        for label in set(row["labels"]) - _GENERIC_LABELS:
            entity_types[label] += row["count"]
    return {
        "total_nodes": sum(row["count"] for row in node_counts),
        "total_edges": sum(row["count"] for row in edge_counts),
        "entity_types": dict(entity_types),
        "relation_types": {row["name"]: row["count"] for row in edge_counts},
    }


async def delete(project, _payload):
    """Atomically remove the group's Graphiti records and lifecycle checkpoint."""
    async with project_lock(project):
        rows, _, _ = await project.graph.driver.execute_query("""
            OPTIONAL MATCH (marker:CivilizationGraph {group_id: $group})
            WITH collect(marker) AS markers
            FOREACH (marker IN markers | SET marker.write_version = coalesce(marker.write_version, 0) + 1)
            WITH markers
            OPTIONAL MATCH (n:Entity|Episodic|Community|Saga {group_id: $group})
            WITH markers, collect(n) AS nodes
            CALL (nodes) {
                UNWIND nodes AS a
                MATCH (a)-[e:RELATES_TO|MENTIONS|HAS_MEMBER|HAS_EPISODE|NEXT_EPISODE {group_id: $group}]->
                      (:Entity|Episodic|Community|Saga {group_id: $group})
                DELETE e
            }
            // A foreign attachment causes the complete transaction to roll back.
            FOREACH (node IN nodes + markers | DELETE node)
            RETURN size(nodes) + size(markers) > 0 AS deleted
        """, params={"group": project.group_id})
    return {"deleted": rows[0]["deleted"]}


OPERATIONS: dict[str, Operation] = {
    "list_nodes": list_nodes,
    "list_edges": list_edges,
    "get_node": get_node,
    "get_edge": get_edge,
    "neighborhood": neighborhood,
    "search": search,
    "search_hybrid": search_hybrid,
    "statistics": statistics,
    "delete": delete,
}
