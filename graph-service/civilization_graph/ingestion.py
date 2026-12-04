"""Register ordered chunk manifests and reconcile committed Graphiti episodes."""

from datetime import datetime, timezone
from hashlib import sha256
import json
import re
from uuid import uuid4

from graphiti_core.nodes import EpisodeType

from .episode_writer import activity_episode_uuid, episode_uuid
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


async def _activity_digest(project: ProjectGraph, uuid: str) -> str | None:
    rows, _, _ = await project.graph.driver.execute_query(
        "MATCH (e:Episodic {group_id: $group_id, uuid: $uuid}) "
        "RETURN e.activity_digest AS digest",
        group_id=project.group_id, uuid=uuid,
    )
    if rows:
        return rows[0]["digest"]
    return None


async def activity_status(project: ProjectGraph, payload: dict) -> dict:
    """Read receipts only. Older writers generated the run UUID in memory."""
    simulation_id = payload.get("simulation_id")
    run_id = payload.get("run_id")
    if (
        set(payload) != {"simulation_id", "run_id"}
        or not isinstance(simulation_id, str)
        or not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", simulation_id)
        or (run_id is not None and (
            not isinstance(run_id, str) or not re.fullmatch(r"[0-9a-f]{32}", run_id)
        ))
    ):
        raise OperationError(400, "invalid_ingestion_payload")

    prefix = f"Civilization simulation {simulation_id} run "
    async with project_lock(project):
        if not _checkpoint(await _marker(project))["complete"]:
            raise OperationError(409, "document_ingestion_incomplete")
        rows, _, _ = await project.graph.driver.execute_query(
            "MATCH (e:Episodic {group_id: $group_id}) "
            "WHERE e.activity_digest IS NOT NULL AND e.source_description STARTS WITH $prefix "
            "RETURN e.source_description AS source, e.uuid AS uuid, e.activity_digest AS digest",
            group_id=project.group_id, prefix=prefix + (run_id or ""),
        )
    receipts = {}
    for row in rows:
        match = re.fullmatch(r"([0-9a-f]{32}) on (twitter|reddit)", row["source"][len(prefix):])
        if not match or (run_id and run_id != match[1]) or row["uuid"] in receipts:
            raise OperationError(409, "activity_conflict")
        run_id = match[1]
        receipts[row["uuid"]] = row["digest"]
    if not run_id:
        raise OperationError(409, "unknown_activity_run")
    return {"run_id": run_id, "receipts": receipts}


async def append_activity(project: ProjectGraph, payload: dict) -> dict:
    if set(payload) != {"activity_id", "simulation_id", "run_id", "platform", "text", "reference_time"}:
        raise OperationError(400, "invalid_ingestion_payload")
    activity_id = payload["activity_id"]
    platform = payload["platform"]
    simulation_id = payload["simulation_id"]
    run_id = payload["run_id"]
    if (
        not isinstance(activity_id, str) or not re.fullmatch(r"[0-9a-f]{32}", activity_id)
        or not isinstance(simulation_id, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", simulation_id)
        or not isinstance(run_id, str) or not re.fullmatch(r"[0-9a-f]{32}", run_id)
        or platform not in ("twitter", "reddit")
        or len(_text(payload["text"])) > 32 * 1024
    ):
        raise OperationError(400, "invalid_ingestion_payload")
    _text(payload["reference_time"])
    try:
        reference_time = datetime.fromisoformat(payload["reference_time"])
        if reference_time.utcoffset() is None:
            raise ValueError
        reference_time = reference_time.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        raise OperationError(400, "invalid_reference_time") from None

    digest = sha256(_canonical([
        simulation_id, run_id, platform, payload["text"], reference_time.isoformat(),
    ]).encode("utf-8")).hexdigest()
    uuid = activity_episode_uuid(project.group_id, activity_id)
    async with project_lock(project):
        marker = await _marker(project)
        if not _checkpoint(marker)["complete"]:
            raise OperationError(409, "document_ingestion_incomplete")
        existing = await _activity_digest(project, uuid)
        if existing is None:
            types = extraction_types(json.loads(marker["ontology"]))
            await project.graph.add_activity_episode(
                marker["ingestion_id"], activity_id, digest,
                name=f"{platform} simulation activity",
                episode_body=payload["text"],
                source_description=f"Civilization simulation {simulation_id} run {run_id} on {platform}",
                reference_time=reference_time,
                source=EpisodeType.text,
                group_id=project.group_id,
                entity_types=types.entities,
                edge_types=types.edges,
                edge_type_map=types.pairs,
            )
            existing = await _activity_digest(project, uuid)
            if existing is None:
                raise OperationError(503, "episode_unavailable")
        if existing != digest:
            raise OperationError(409, "activity_conflict")
    return {"episode_uuid": uuid}


OPERATIONS: dict[str, Operation] = {
    "initialize": initialize,
    "status": status,
    "append": append,
    "append_activity": append_activity,
    "activity_status": activity_status,
}
