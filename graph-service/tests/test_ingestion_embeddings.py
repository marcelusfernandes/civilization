from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from graphiti_core.embedder.openai import OpenAIEmbedderConfig

from civilization_graph.runtime import NativeDimensionEmbedder


@pytest.mark.asyncio
@pytest.mark.parametrize("indices", [[0], [0, 0], [0, 2], [-1, 0], [0, 1, 2]])
async def test_invalid_batch_indices_raise_before_vectors_are_returned(indices):
    data = [SimpleNamespace(index=index, embedding=[1.0, 2.0]) for index in indices]
    client = SimpleNamespace(embeddings=SimpleNamespace(create=AsyncMock(return_value=SimpleNamespace(data=data))))
    embedder = NativeDimensionEmbedder(OpenAIEmbedderConfig(embedding_dim=2), client)
    with pytest.raises(ValueError, match="unexpected embedding indices"):
        await embedder.create_batch(["first", "second"])


@pytest.mark.asyncio
async def test_embedding_results_are_ordered_by_index():
    data = [SimpleNamespace(index=index, embedding=[float(index), 0.0]) for index in [1, 0]]
    client = SimpleNamespace(embeddings=SimpleNamespace(create=AsyncMock(return_value=SimpleNamespace(data=data))))
    embedder = NativeDimensionEmbedder(OpenAIEmbedderConfig(embedding_dim=2), client)
    assert await embedder.create_batch(["first", "second"]) == [[0.0, 0.0], [1.0, 0.0]]
    with pytest.raises(ValueError, match="unexpected embedding indices"):
        await embedder.create("single")
