from datetime import datetime, timezone
from hashlib import sha256
from unittest.mock import Mock

import pytest

from app.services.graph.ingestion import GraphIngestion


def test_registers_ordered_chunk_hashes_and_resends_only_the_selected_chunk():
    project = Mock()
    adapter = GraphIngestion(project)
    reference_time = datetime(2025, 1, 1, tzinfo=timezone.utc)
    ontology = {"entity_types": [], "edge_types": []}
    chunks = ["Primeiro relatório", "Second report", "Primeiro relatório"]

    adapter.initialize(ontology, chunks, source_description="Synthetic upload", reference_time=reference_time)
    project.ingest.assert_called_once_with("initialize", {
        "ontology": ontology,
        "source_description": "Synthetic upload",
        "reference_time": reference_time.isoformat(),
        "chunk_digests": [sha256(chunk.encode("utf-8")).hexdigest() for chunk in chunks],
    })
    adapter.status()
    project.ingest.assert_called_with("status", {})
    adapter.append("ingestion-123", 1, chunks[1])
    project.ingest.assert_called_with("append", {
        "ingestion_id": "ingestion-123", "index": 1, "text": chunks[1],
    })


@pytest.mark.parametrize("chunks", ["whole text", [" "], [None], ["\x00"], ["\ud800"]])
def test_malformed_document_chunks_never_initialize_a_manifest(chunks):
    project = Mock()
    adapter = GraphIngestion(project)
    with pytest.raises(ValueError):
        adapter.initialize({}, chunks, source_description="Test", reference_time=datetime.now(timezone.utc))
    project.ingest.assert_not_called()
