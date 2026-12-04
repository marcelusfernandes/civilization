import asyncio
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from starlette.testclient import TestClient

from civilization_graph import ingestion, reads
from civilization_graph.runtime import GraphRuntime
from civilization_graph.server import create_app


@pytest.fixture
def runtime(settings):
    def factory(settings, resources):
        graph = SimpleNamespace(
            driver=SimpleNamespace(
                _init_task=asyncio.create_task(asyncio.sleep(0)), execute_query=AsyncMock(),
            ),
            loop=asyncio.get_running_loop(),
        )
        return graph
    return GraphRuntime(settings, factory)


def test_private_extension_modules_get_their_own_routes(monkeypatch, settings, runtime):
    async def ingest(project, payload):
        assert asyncio.get_running_loop() is project.graph.loop
        return {"group": project.group_id, "payload": payload, "area": "ingestion"}

    async def read(project, payload):
        assert asyncio.get_running_loop() is project.graph.loop
        return {"group": project.group_id, "area": "reads"}

    monkeypatch.setitem(ingestion.OPERATIONS, "check", ingest)
    monkeypatch.setitem(reads.OPERATIONS, "check", read)
    auth = {"Authorization": f"Bearer {settings.token}"}
    body = {"graph_id": "opaque/project", "payload": {"graph_id": "payload-cannot-override"}}
    with TestClient(create_app(settings, runtime)) as client:
        assert client.get("/ready").json() == {"status": "ready"}
        assert client.post("/v1/ingestion/check", json=body).status_code == 401
        assert client.post("/v1/reads/check", headers=auth, json={}).status_code == 400
        assert client.post("/v1/reads/not-registered", headers=auth, json=body).status_code == 404
        with ThreadPoolExecutor(max_workers=4) as workers:
            def run(area):
                return client.post(f"/v1/{area}/check", headers=auth, json=body).json()
            calls = list(workers.map(run, ["ingestion", "reads"] * 4))
        assert {call["area"] for call in calls} == {"ingestion", "reads"}
        assert len({call["group"] for call in calls}) == 1
        other = client.post("/v1/reads/check", headers=auth, json=dict(body, graph_id="other")).json()
        assert other["group"] != calls[0]["group"]
    with TestClient(create_app(settings, runtime)) as client:
        assert client.get("/ready").status_code == 200


def test_readiness_redacts_failure(settings, runtime, monkeypatch):
    monkeypatch.setattr(runtime, "ready", AsyncMock(side_effect=OSError("synthetic-secret")))
    with TestClient(create_app(settings, runtime)) as client:
        response = client.get("/ready")
    assert response.status_code == 503
    assert response.json() == {"error": "graph_unavailable"}


def test_operation_timeout_cancels_handler(settings, runtime, monkeypatch):
    cancelled = []

    async def slow(project, payload):
        try:
            await asyncio.sleep(30)
        finally:
            cancelled.append(True)

    monkeypatch.setitem(reads.OPERATIONS, "check", slow)
    app = create_app(replace(settings, operation_timeout=0.05), runtime)
    with TestClient(app) as client:
        response = client.post(
            "/v1/reads/check", headers={"Authorization": f"Bearer {settings.token}"},
            json={"graph_id": "project", "payload": {}},
        )
    assert response.status_code == 504
    assert response.json() == {"error": "graph_timeout"}
    assert cancelled == [True]
