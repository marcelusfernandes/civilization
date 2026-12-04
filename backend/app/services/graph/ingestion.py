"""Backend adapter for one resumable, ordered Graphiti ingestion per graph."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256

from .client import ProjectGraphClient


@dataclass(frozen=True)
class GraphIngestion:
    """Use a project-owned graph ID for the lifetime of a build and its retries.

    Initialize with the same ontology, ordered chunks and source description on
    retry. Resume from completed_count. Pass the returned ingestion_id and the
    original chunk at that index to append. The first accepted reference time
    is retained across retries. After a timeout, call status or retry the same
    append to reconcile Neo4j's committed result.
    """

    project: ProjectGraphClient

    def initialize(
        self, ontology: dict, chunks: Sequence[str], *,
        source_description: str, reference_time: datetime,
    ) -> dict:
        """Register the ordered manifest and return its durable checkpoint."""
        if not isinstance(chunks, Sequence) or isinstance(chunks, (str, bytes)):
            raise ValueError("Supply a sequence of document chunks")
        if not isinstance(reference_time, datetime) or reference_time.utcoffset() is None:
            raise ValueError("Episode reference time must include a time zone")

        digests = []
        for chunk in chunks:
            if not isinstance(chunk, str) or not chunk.strip() or "\x00" in chunk:
                raise ValueError("Document chunks must contain non-empty text")
            try:
                digests.append(sha256(chunk.encode("utf-8")).hexdigest())
            except UnicodeEncodeError:
                raise ValueError("Document chunks must contain valid Unicode") from None
        return self.project.ingest("initialize", {
            "ontology": ontology,
            "chunk_digests": digests,
            "source_description": source_description,
            "reference_time": reference_time.isoformat(),
        })

    def status(self) -> dict:
        """Return ingestion_id, episode_count, completed_count, complete and reference_time."""
        return self.project.ingest("status", {})

    def append(self, ingestion_id: str, index: int, text: str) -> dict:
        """Commit the next zero-based chunk, or replay one already committed."""
        return self.project.ingest("append", {
            "ingestion_id": ingestion_id,
            "index": index,
            "text": text,
        })
