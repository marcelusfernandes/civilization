"""Graph references and the document build workflow."""

from datetime import datetime, timezone
from uuid import uuid4

from .ingestion import GraphIngestion
from .reads import ProjectGraphReads


LOCAL_GRAPH_PREFIX = "local_"


def is_local_graph(graph_id: str | None) -> bool:
    return isinstance(graph_id, str) and graph_id.startswith(LOCAL_GRAPH_PREFIX)


def new_local_graph_id() -> str:
    return f"{LOCAL_GRAPH_PREFIX}{uuid4().hex}"


def build_local_graph(client, ontology, chunks, *, project_id, on_progress):
    """Register the manifest or continue at the last committed episode."""
    ingestion = GraphIngestion(client)
    checkpoint = ingestion.initialize(
        ontology,
        chunks,
        source_description=f"Civilization project {project_id}",
        reference_time=datetime.now(timezone.utc),
    )
    completed = checkpoint["completed_count"]
    on_progress(completed, len(chunks))
    for index in range(completed, len(chunks)):
        ingestion.append(checkpoint["ingestion_id"], index, chunks[index])
        on_progress(index + 1, len(chunks))
    return ProjectGraphReads(client).graph_data()
