import pytest

from civilization_graph.settings import Settings


@pytest.fixture
def graph_env():
    return {
        "GRAPH_NEO4J_URI": "bolt://127.0.0.1:7687",
        "GRAPH_NEO4J_PASSWORD": "synthetic-database-password",
        "GRAPH_GENERATION_BASE_URL": "http://127.0.0.1:1/generation",
        "GRAPH_GENERATION_API_KEY": "synthetic-generation-key",
        "GRAPH_GENERATION_MODEL": "synthetic-generation",
        "GRAPH_EMBEDDING_BASE_URL": "http://127.0.0.1:1/embedding",
        "GRAPH_EMBEDDING_API_KEY": "synthetic-embedding-key",
        "GRAPH_EMBEDDING_MODEL": "synthetic-embedding",
        "GRAPH_EMBEDDING_DIMENSIONS": "4",
        "GRAPH_SERVICE_TOKEN": "synthetic-token-" * 3,
    }


@pytest.fixture
def settings(graph_env):
    return Settings.from_env(graph_env)
