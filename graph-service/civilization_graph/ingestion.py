"""Register ordered chunk manifests and reconcile committed Graphiti episodes."""

from datetime import datetime, timezone
from hashlib import sha256
import json
import re
from uuid import uuid4

from graphiti_core.nodes import EpisodeType

from .episode_writer import episode_uuid
from .ontology import extraction_types
from .project_state import project_lock
from .protocol import Operation, OperationError
from .runtime import ProjectGraph


def _text(value: object) -> bytes:
    if isinstance(value, str) and value.strip() and "\x00" not in value:
        try:
            return value.encode("utf-8")
        except UnicodeEncodeError:
            pass
    raise OperationError(400, "invalid_ingestion_payload")


def _canonical(value: object) -> str:
    try:
        return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError, RecursionError):
        raise OperationError(400, "invalid_ingestion_payload") from None


def _checkpoint(marker) -> dict:
    total = len(marker["chunk_digests"])
    completed = marker["completed_count"]
    return {
        "ingestion_id": marker["ingestion_id"],
        "episode_count": total,
        "completed_count": completed,
        "complete": completed == total,
        "reference_time": marker["reference_time"],
    }


async def _marker(project: ProjectGraph):
    rows, _, _ = await project.graph.driver.execute_query(
        "MATCH (g:CivilizationGraph {group_id: $group_id}) RETURN properties(g) AS marker",
        group_id=project.group_id,
    )
    if not rows or not rows[0]["marker"].get("ingestion_id"):
        raise OperationError(404, "graph_not_found")
    return rows[0]["marker"]


async def initialize(project: ProjectGraph, payload: dict) -> dict:
    if set(payload) != {"ontology", "chunk_digests", "source_description", "reference_time"}:
        raise OperationError(400, "invalid_ingestion_payload")
    digests = payload["chunk_digests"]
    if not isinstance(digests, list) or any(
        not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest)
        for digest in digests
    ):
        raise OperationError(400, "invalid_ingestion_payload")

    description = payload["source_description"]
    _text(description)
    _text(payload["reference_time"])
    try:
        reference_time = datetime.fromisoformat(payload["reference_time"])
        if reference_time.utcoffset() is None:
            raise ValueError
        reference_time = reference_time.astimezone(timezone.utc).isoformat()
    except (ValueError, OverflowError):
        raise OperationError(400, "invalid_reference_time") from None

    ontology = payload["ontology"]
    extraction_types(ontology)
    ontology_json = _canonical(ontology)
    manifest = _canonical([ontology_json, digests, description])
    fingerprint = sha256(manifest.encode("utf-8")).hexdigest()

    # The source time of the first successful initialization is authoritative.
    # A retry may propose a new wall-clock time without changing the manifest.
    async with project_lock(project):
        rows, _, _ = await project.graph.driver.execute_query(
            "MERGE (g:CivilizationGraph {group_id: $group_id}) "
            "ON CREATE SET g += $initial "
            "RETURN properties(g) AS marker",
            group_id=project.group_id,
            initial={
                "ingestion_id": str(uuid4()),
                "fingerprint": fingerprint,
                "ontology": ontology_json,
                "chunk_digests": digests,
                "source_description": description,
                "reference_time": reference_time,
                "completed_count": 0,
            },
        )
    marker = rows[0]["marker"]
    if marker.get("fingerprint") != fingerprint:
        raise OperationError(409, "ingestion_conflict")
    return _checkpoint(marker)


async def status(project: ProjectGraph, payload: dict) -> dict:
    if payload:
        raise OperationError(400, "invalid_ingestion_payload")
    return _checkpoint(await _marker(project))


async def append(project: ProjectGraph, payload: dict) -> dict:
    if set(payload) != {"ingestion_id", "index", "text"} or type(payload["index"]) is not int:
        raise OperationError(400, "invalid_ingestion_payload")
    text = _text(payload["text"])
    async with project_lock(project):
        return await _append(project, payload, text)


async def _append(project: ProjectGraph, payload: dict, text: bytes) -> dict:
    marker = await _marker(project)
    if payload["ingestion_id"] != marker["ingestion_id"]:
        raise OperationError(409, "ingestion_conflict")
    index = payload["index"]
    if not 0 <= index < len(marker["chunk_digests"]):
        raise OperationError(400, "invalid_chunk_index")
    if sha256(text).hexdigest() != marker["chunk_digests"][index]:
        raise OperationError(409, "ingestion_conflict")
    if marker["completed_count"] < index:
        raise OperationError(409, "chunk_out_of_order")

    if marker["completed_count"] == index:
        types = extraction_types(json.loads(marker["ontology"]))
        await project.graph.add_document_episode(
            marker["ingestion_id"], index,
            episode_body=payload["text"],
            source_description=marker["source_description"],
            reference_time=datetime.fromisoformat(marker["reference_time"]),
            source=EpisodeType.text,
            group_id=project.group_id,
            entity_types=types.entities,
            edge_types=types.edges,
            edge_type_map=types.pairs,
        )

    # A managed transaction may have committed even if its response was lost.
    # Check the episode itself through a fresh read before acknowledging it.
    uuid = episode_uuid(project.group_id, marker["ingestion_id"], index)
    rows, _, _ = await project.graph.driver.execute_query(
        "MATCH (g:CivilizationGraph {group_id: $group_id, ingestion_id: $ingestion_id}) "
        "MATCH (e:Episodic {group_id: $group_id, uuid: $uuid}) "
        "RETURN properties(g) AS marker",
        group_id=project.group_id, ingestion_id=marker["ingestion_id"], uuid=uuid,
    )
    if not rows or rows[0]["marker"]["completed_count"] <= index:
        raise OperationError(503, "episode_unavailable")
    return {**_checkpoint(rows[0]["marker"]), "episode_uuid": uuid}


OPERATIONS: dict[str, Operation] = {
    "initialize": initialize,
    "status": status,
    "append": append,
}
