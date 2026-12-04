from concurrent.futures import ThreadPoolExecutor
from importlib.util import find_spec

from flask import Flask
import httpx
import pytest

from app import create_app
from app.config import Config
from app.services.graph.client import GraphServiceClient, GraphServiceError


@pytest.fixture
def config():
    app = Flask(__name__)
    app.config.update(
        GRAPH_SERVICE_URL="http://graph-service:8000",
        GRAPH_SERVICE_TOKEN="synthetic-test-token-" * 3,
    )
    return app.config


def test_graph_id_is_mandatory_before_sending(config):
    client = GraphServiceClient.from_config(config)
    for graph_id in (None, "", " ", "\n", "a" * 257):
        with pytest.raises(ValueError):
            client.for_project(graph_id)
    with pytest.raises(ValueError):
        client.for_project("valid").read("../private", {})


def test_scoped_transport_can_be_shared_with_background_workers(config, monkeypatch):
    def handler(request):
        import json
        assert request.headers["Authorization"] == f"Bearer {config['GRAPH_SERVICE_TOKEN']}"
        assert request.url.path in {"/v1/ingestion/add", "/v1/reads/list"}
        body = json.loads(request.content)
        assert body["graph_id"] == "opaque/project%2F"
        return httpx.Response(200, json={"scope": body["graph_id"]})

    client_class = httpx.Client
    monkeypatch.setattr(
        httpx, "Client",
        lambda **kwargs: client_class(transport=httpx.MockTransport(handler), **kwargs),
    )
    scoped = GraphServiceClient.from_config(config).for_project("opaque/project%2F")
    with ThreadPoolExecutor(max_workers=4) as workers:
        futures = [workers.submit(scoped.read, "list", {}) for _ in range(5)]
        futures.append(workers.submit(scoped.ingest, "add", {"graph_id": "other"}))
    assert [result.result() for result in futures] == [{"scope": "opaque/project%2F"}] * 6


def test_transport_bounds_timeout_and_does_not_leak_upstream_error(config, monkeypatch):
    def handler(request):
        raise httpx.ReadTimeout("sensitive error")
    client_class = httpx.Client
    monkeypatch.setattr(
        httpx, "Client",
        lambda **kwargs: client_class(transport=httpx.MockTransport(handler), **kwargs),
    )
    with pytest.raises(GraphServiceError, match="timed out") as caught:
        GraphServiceClient.from_config(config).for_project("project").read("list", {})
    assert caught.value.code == "graph_timeout"
    assert "sensitive" not in str(caught.value)


def test_malformed_graph_config_reports_field_without_credentials(config):
    config["GRAPH_SERVICE_URL"] = "http://user:password@graph-service:8000"
    with pytest.raises(GraphServiceError, match="GRAPH_SERVICE_URL") as caught:
        GraphServiceClient.from_config(config)
    assert "password" not in str(caught.value)


def test_flask_starts_with_a_file_token_without_a_cloud_sdk(tmp_path, monkeypatch):
    token = tmp_path / "graph-token"
    token.write_text("synthetic-test-token-" * 3, encoding="ascii")
    monkeypatch.setattr(Config, "GRAPH_SERVICE_TOKEN_FILE", str(token))
    monkeypatch.setattr(Config, "GRAPH_SERVICE_TOKEN", None)
    monkeypatch.setattr(Config, "LLM_API_KEY", "fixture-key")
    monkeypatch.delenv("ZEP_API_KEY", raising=False)
    assert find_spec("zep_cloud") is None
    assert Config.validate() == []
    assert create_app().test_client().get("/health").get_json()["status"] == "ok"


def test_flask_configuration_reports_missing_graph_credentials(monkeypatch):
    monkeypatch.setattr(Config, "GRAPH_SERVICE_TOKEN_FILE", None)
    monkeypatch.setattr(Config, "GRAPH_SERVICE_TOKEN", None)
    monkeypatch.setattr(Config, "LLM_API_KEY", "fixture-key")
    assert Config.validate() == ["Set a valid GRAPH_SERVICE_TOKEN or GRAPH_SERVICE_TOKEN_FILE"]
