"""Exercise Civilization and the real private Graphiti API across process restarts."""

from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import os
from pathlib import Path
from secrets import token_hex
import socket
import subprocess
import sys
from time import monotonic, sleep
from uuid import NAMESPACE_URL, uuid5

import httpx
import pytest

from app.services.text_processor import TextProcessor

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "scripts" / "graph-local-fixture.py"
REPORT_QUESTION = "Which partnership took shape?"


def loopback_port():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


def wait_until(condition, timeout=90):
    deadline = monotonic() + timeout
    while monotonic() < deadline:
        value = condition()
        if value:
            return value
        sleep(0.15)
    pytest.fail("Timed out waiting for local workflow state")


@pytest.fixture
def servers(tmp_path):
    uri = os.environ.get("GRAPH_WORKFLOW_NEO4J_URI")
    if not uri:
        pytest.skip("Supply GRAPH_WORKFLOW_NEO4J_URI for a disposable Neo4j instance")
    service_python = os.environ["GRAPH_WORKFLOW_SERVICE_PYTHON"]
    password_file = Path(os.environ["GRAPH_WORKFLOW_NEO4J_PASSWORD_FILE"]).resolve()
    token_file = tmp_path / "fixture-token"
    token_file.write_text(token_hex(32), encoding="ascii")
    service_port, backend_port = loopback_port(), loopback_port()
    while service_port == backend_port:
        backend_port = loopback_port()
    service_url = f"http://127.0.0.1:{service_port}"
    backend_url = f"http://127.0.0.1:{backend_port}"
    processes = []

    def start(python, component, port, endpoint, extra):
        log_path = tmp_path / f"{component}.log"
        with log_path.open("ab") as log:
            process = subprocess.Popen(
                [python, str(FIXTURE), component, "--state", str(tmp_path), "--port", str(port),
                 "--token-file", str(token_file), *extra],
                stdout=log, stderr=subprocess.STDOUT, cwd=ROOT,
            )
        processes.append(process)

        def ready():
            if process.poll() is not None:
                pytest.fail(log_path.read_text(encoding="utf-8", errors="replace"))
            try:
                with httpx.Client(trust_env=False) as client:
                    return client.get(endpoint).status_code == 200
            except httpx.TransportError:
                return False

        wait_until(ready)
        return process

    def stop():
        for process in reversed(processes):
            if process.poll() is None:
                process.kill()
                process.wait(timeout=10)
        processes.clear()

    def restart():
        stop()
        start(service_python, "service", service_port, service_url + "/ready", [
            "--bolt-uri", uri, "--password-file", str(password_file),
        ])
        start(sys.executable, "backend", backend_port, backend_url + "/health", [
            "--service-port", str(service_port),
        ])

    try:
        restart()
        with httpx.Client(base_url=backend_url, trust_env=False, timeout=15) as backend:
            with httpx.Client(base_url=service_url, trust_env=False, timeout=15) as service:
                yield backend, service, restart, stop, tmp_path
    finally:
        stop()


def success(response):
    assert response.status_code == 200, response.text
    assert response.json()["success"] is True, response.text
    return response.json()["data"]


def test_legacy_copy_can_fail_retry_and_roll_back_without_changing_original(servers):
    backend, _, restart, _, state = servers
    original_id = "proj_fixture_legacy"
    legacy_graph = "fixture-zep-id"
    extract_path = ROOT / "tests" / "fixtures" / "graph-collaboration-north.txt"
    original = state / "projects" / original_id
    original.mkdir(parents=True)
    (original / "extracted_text.txt").write_bytes(extract_path.read_bytes())
    (original / "project.json").write_text(json.dumps({
        "project_id": original_id, "name": "Fixture recovery",
        "status": "graph_building", "graph_id": legacy_graph,
        "graph_build_task_id": "stale-task", "zep_batch_id": "stale-batch",
        "zep_batch_operation_id": "stale-digest",
        "simulation_requirement": "Discuss the synthetic collaboration.",
    }), encoding="utf-8")
    simulation = state / "simulations" / "sim_fixture_saved"
    simulation.mkdir(parents=True)
    (simulation / "state.json").write_text(json.dumps({
        "project_id": original_id, "graph_id": legacy_graph,
    }), encoding="utf-8")
    reports = state / "reports"
    reports.mkdir()
    (reports / "report_fixture_saved.json").write_text(json.dumps({
        "report_id": "report_fixture_saved", "simulation_id": simulation.name,
        "graph_id": legacy_graph, "status": "completed",
        "simulation_requirement": "Discuss the synthetic collaboration.",
        "markdown_content": "# Stored fixture report",
    }), encoding="utf-8")
    original_files = {
        path: path.read_bytes()
        for directory in (original, simulation, reports) for path in directory.iterdir()
    }

    recovery_url = f"/api/graph/project/{original_id}/recovery"
    details = success(backend.get(recovery_url))
    assert details["can_recover"] and details["has_batch"]
    assert details["copy_project_id"] is None
    assert details["reports"][0]["report_id"] == "report_fixture_saved"
    assert backend.post(recovery_url, json={"confirm": False}).status_code == 400
    assert success(backend.get(recovery_url))["copy_project_id"] is None

    created = backend.post(recovery_url, json={"confirm": True})
    assert created.status_code == 201, created.text
    copy_id = created.json()["data"]["project_id"]
    assert copy_id != original_id

    def build():
        return success(backend.post("/api/graph/build", json={"project_id": copy_id}))

    def terminal_task(task_id):
        def terminal():
            task = success(backend.get(f"/api/graph/task/{task_id}"))
            return task if task["status"] in {"failed", "completed"} else None

        return wait_until(terminal)

    (state / "fail-next-append").touch()
    first = build()
    project_url = f"/api/graph/project/{copy_id}"
    graph_id = success(backend.get(project_url))["graph_id"]
    assert graph_id.startswith("local_")
    assert graph_id != legacy_graph
    assert terminal_task(first["task_id"])["status"] == "failed"
    assert success(backend.get(f"/api/graph/project/{original_id}"))["graph_id"] == legacy_graph
    assert success(backend.get("/api/report/report_fixture_saved"))["markdown_content"] == "# Stored fixture report"

    restart()
    second = build()
    assert success(backend.get(project_url))["graph_id"] == graph_id
    assert second["task_id"] != first["task_id"]
    assert terminal_task(second["task_id"])["status"] == "completed"
    graph = success(backend.get(f"/api/graph/data/{graph_id}"))
    assert "Ada Example" in {node["name"] for node in graph["nodes"]}

    discarded = backend.delete(f"{recovery_url}/{copy_id}")
    assert discarded.status_code == 200, discarded.text
    assert success(backend.get(recovery_url))["copy_project_id"] is None
    assert backend.get(f"/api/graph/data/{graph_id}").status_code == 404
    assert {path: path.read_bytes() for path in original_files} == original_files
    assert not (state / "zep-attempts.txt").exists()


def test_two_project_upload_restart_resume_and_delete(servers):
    backend, service, restart, stop, state = servers

    def upload(region):
        filename = f"graph-collaboration-{region}.txt"
        text = (ROOT / "tests" / "fixtures" / filename).read_bytes()
        result = success(backend.post("/api/graph/ontology/generate", data={
            "simulation_requirement": REPORT_QUESTION,
            "project_name": region.title(),
        }, files={"files": (filename, text, "text/plain")}))
        return result["project_id"]

    def build(project_id, **settings):
        return success(backend.post("/api/graph/build", json={"project_id": project_id, **settings}))

    def task(task_id):
        return success(backend.get(f"/api/graph/task/{task_id}"))

    def finish(task_id, status="completed"):
        def terminal():
            result = task(task_id)
            return result if result["status"] in {"failed", "completed"} else None

        result = wait_until(terminal)
        assert result["status"] == status, result
        return result

    def graph_data(graph_id):
        return success(backend.get(f"/api/graph/data/{graph_id}"))

    def episodes(graph_id):
        response = service.get(f"/fixture/episodes/{graph_id}")
        response.raise_for_status()
        return response.json()

    def verify_graph(graph_id, graph):
        assert graph["graph_id"] == graph_id
        nodes, edges = graph["nodes"], graph["edges"]
        assert graph["node_count"] == len(nodes)
        assert graph["edge_count"] == len(edges)
        assert {node["name"] for node in nodes} == {"Ada Example", "Synthetic Observatory"}
        assert all({"uuid", "name", "labels", "summary", "attributes", "created_at"} <= node.keys() for node in nodes)
        assert edges
        for edge in edges:
            assert edge["source_node_name"] == "Ada Example"
            assert edge["target_node_name"] == "Synthetic Observatory"
            assert edge["fact_type"] == "COLLABORATES_WITH"
            assert edge["episodes"]
            assert {"uuid", "fact", "source_node_uuid", "target_node_uuid", "attributes",
                    "created_at", "valid_at", "invalid_at", "expired_at"} <= edge.keys()
        return {node["uuid"] for node in nodes}

    north, south = upload("north"), upload("south")
    (state / "fail-next-append").touch()
    first = build(north)
    failed = finish(first["task_id"], "failed")
    assert failed["progress"] >= 10
    project_url = f"/api/graph/project/{north}"
    north_graph = success(backend.get(project_url))["graph_id"]
    assert north_graph.startswith("local_")
    assert episodes(north_graph) == []
    assert backend.post("/api/graph/build", json={
        "project_id": north, "chunk_size": 650,
    }).status_code == 409

    (state / "pause-second-append").touch()
    retry = build(north)
    assert retry["resumed"] is True and retry["task_id"] != first["task_id"]
    wait_until((state / "second-append-reached").exists)
    progress = task(retry["task_id"])
    assert progress["status"] == "processing" and 0 < progress["progress"] < 100
    with ThreadPoolExecutor(max_workers=2) as pool:
        builds = list(pool.map(build, (north, north)))
    assert all(response["reused"] and response["task_id"] == retry["task_id"] for response in builds)
    assert backend.post(project_url + "/reset").status_code == 409
    assert backend.delete(f"/api/graph/delete/{north_graph}").status_code == 409
    committed = episodes(north_graph)
    assert len(committed) == 1

    stop()
    (state / "pause-second-append").unlink()
    restart()
    assert backend.get(f"/api/graph/task/{retry['task_id']}").status_code == 404
    assert success(backend.get(project_url))["status"] == "graph_building"
    resumed = build(north)
    assert resumed["resumed"] is True and resumed["task_id"] != retry["task_id"]
    result = finish(resumed["task_id"])
    assert result["progress"] == 100
    assert result["result"]["graph_id"] == north_graph
    assert "zep_batch_id" not in result["result"]
    chunks = TextProcessor.split_text(
        (state / "projects" / north / "extracted_text.txt").read_text(encoding="utf-8"),
        chunk_size=500, overlap=50,
    )
    recovered = episodes(north_graph)
    assert len(recovered) == len(chunks) == result["result"]["chunk_count"]
    checkpoint = service.post("/v1/ingestion/status", headers={"Authorization": f"Bearer {(state / 'fixture-token').read_text(encoding='ascii')}"},
                              json={"graph_id": north_graph, "payload": {}})
    checkpoint.raise_for_status()
    ingestion_id = checkpoint.json()["ingestion_id"]
    group_id = "civ_" + sha256(north_graph.encode()).hexdigest()
    expected = {str(uuid5(NAMESPACE_URL, f"civilization:{group_id}:{ingestion_id}:{i}")) for i in range(len(chunks))}
    assert {row["uuid"] for row in recovered} == expected
    assert committed[0] in recovered and {row["content"] for row in recovered} == set(chunks)

    south_graph = finish(build(south)["task_id"])["result"]["graph_id"]
    assert north_graph != south_graph
    north_data, south_data = graph_data(north_graph), graph_data(south_graph)
    assert verify_graph(north_graph, north_data).isdisjoint(verify_graph(south_graph, south_data))

    restart()
    assert graph_data(north_graph) == north_data
    assert graph_data(south_graph) == south_data
    assert build(north)["reused"] is True
    assert backend.get("/api/graph/data/local_missing").status_code == 404
    assert backend.post("/api/simulation/create", json={
        "project_id": north, "graph_id": south_graph,
    }).status_code == 409
    simulation = success(backend.post("/api/simulation/create", json={"project_id": north}))
    simulation_id = simulation["simulation_id"]
    assert simulation["graph_id"] == north_graph
    path = f"/api/simulation/{simulation_id}"
    entities_url = f"/api/simulation/entities/{north_graph}"
    entities = success(backend.get(entities_url))
    assert entities["total_count"] == entities["filtered_count"] == 2
    assert set(entities["entity_types"]) == {"Person", "Organization"}
    person = success(backend.get(entities_url + "/by-type/Person"))["entities"][0]
    assert person["attributes"] == {"role": "mathematician"}
    org = next(entity for entity in entities["entities"] if "Organization" in entity["labels"])
    assert org["attributes"] == {"sector": "science"}
    assert success(backend.get(entities_url + "/" + org["uuid"])) == org
    assert {edge["direction"] for edge in org["related_edges"]} == {"incoming"}
    assert {edge["direction"] for edge in person["related_edges"]} == {"outgoing"}
    assert {edge["source_node_uuid"] for edge in org["related_edges"]} == {person["uuid"]}
    assert {node["uuid"] for node in person["related_nodes"]} == {org["uuid"]}
    assert backend.get(entities_url + "/" + south_data["nodes"][0]["uuid"]).status_code == 404
    assert backend.get("/api/simulation/entities/local_missing").status_code == 404

    def prepare(*entity_types):
        return success(backend.post("/api/simulation/prepare", json={
            "simulation_id": simulation_id, "entity_types": list(entity_types), "parallel_profile_count": 1,
        }))

    assert finish(prepare("MissingType")["task_id"], "failed")["error"]
    # An unavailable enrichment service fails preparation rather than silently
    # writing incomplete personas. Retrying the same simulation recovers.
    (state / "fail-next-search").touch()
    failed = finish(prepare("Person")["task_id"], "failed")
    assert "Graph operation failed" in failed["error"]
    pending = prepare("Person")
    assert pending["expected_entities_count"] == 1
    ready = finish(pending["task_id"])
    assert ready["progress"] == 100
    assert ready["result"]["status"] == "ready"
    assert ready["result"]["entities_count"] == 1
    assert success(backend.post("/api/simulation/prepare", json={
        "simulation_id": simulation_id,
    }))["already_prepared"] is True

    for platform, field in (("twitter", "follower_count"), ("reddit", "karma")):
        profiles = success(backend.get(path + "/profiles", params={"platform": platform}))
        assert profiles["count"] == 1
        profile = profiles["profiles"][0]
        assert profile["name"] == person["name"]
        if platform == "twitter":
            assert profile["description"] == "Synthetic profile bio"
            assert profile["user_char"] == "Synthetic profile bio Synthetic profile persona"
        else:
            assert profile["bio"] == "Synthetic profile bio"
            assert profile["persona"] == "Synthetic profile persona"
            assert field in profile
        generated = success(backend.post("/api/simulation/generate-profiles", json={
            "graph_id": north_graph, "entity_types": ["Person"], "platform": platform,
        }))
        assert generated["count"] == 1 and field in generated["profiles"][0]
    config = success(backend.get(path + "/config"))
    assert config["graph_id"] == north_graph
    assert config["time_config"]["total_simulation_hours"] == 36
    assert config["event_config"]["hot_topics"] == ["research"]
    assert len(config["agent_configs"]) == 1

    prompts = [json.loads(line) for line in (state / "profile-prompts.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(prompts) == 3
    north_evidence = next(edge["fact"] for edge in north_data["edges"] if edge["invalid_at"] is None)
    south_evidence = next(edge["fact"] for edge in south_data["edges"] if edge["invalid_at"] is None)
    north_history = next(edge["fact"] for edge in north_data["edges"] if edge["invalid_at"] is not None)
    assert north_evidence != south_evidence
    assert all(north_evidence in prompt and south_evidence not in prompt for prompt in prompts)
    assert all("mathematician" in prompt and org["name"] in prompt for prompt in prompts)

    # Keep the reporting walkthrough deterministic: use a terminal runner
    # fixture and the real Graphiti/Neo4j graph, without launching model-driven OASIS.
    assert backend.post("/api/report/generate", json={"simulation_id": simulation_id}).status_code == 409
    run_state = state / "simulations" / simulation_id / "run_state.json"
    run_state.write_text(json.dumps({
        "runner_status": "completed", "local_graph_id": north_graph,
        "graph_memory_incomplete": False,
    }), encoding="utf-8")
    pending_report = success(backend.post("/api/report/generate", json={"simulation_id": simulation_id}))

    def completed_report():
        response = backend.get(f"/api/report/{pending_report['report_id']}")
        if response.status_code == 404:
            return None
        report = success(response)
        assert report["status"] != "failed", report
        return report if report["status"] == "completed" else None

    report = wait_until(completed_report)
    chat = success(backend.post("/api/report/chat", json={
        "simulation_id": simulation_id, "message": REPORT_QUESTION,
    }))
    assert north_evidence in report["markdown_content"]
    assert chat["response"] == north_evidence
    assert chat["sources"] == [REPORT_QUESTION]
    assert south_evidence not in report["markdown_content"]
    prompts = [json.loads(line) for line in (state / "report-prompts.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(prompts) == 3
    assert all(north_evidence in prompt and south_evidence not in prompt for prompt in prompts)
    assert north_history not in prompts[0] and north_history not in prompts[-1]

    stats = success(backend.post("/api/report/tools/statistics", json={"graph_id": north_graph}))
    assert stats["total_nodes"] == north_data["node_count"]
    search = success(backend.post("/api/report/tools/search", json={
        "graph_id": north_graph, "query": REPORT_QUESTION,
    }))
    assert north_evidence in search["facts"] and north_history not in search["facts"]
    matched = next(edge for edge in search["edges"] if edge["fact"] == north_evidence)
    assert matched["episodes"] and matched["evidence_status"] == "current"
    historical = success(backend.post("/api/report/tools/search", json={
        "graph_id": north_graph, "query": "collaborates", "as_of": "2021-01-01T00:00:00Z",
    }))
    assert north_history in historical["facts"] and north_evidence not in historical["facts"]
    (state / "fail-next-search").touch()
    failed = backend.post("/api/report/tools/search", json={"graph_id": north_graph, "query": REPORT_QUESTION})
    assert failed.status_code == 503 and failed.json()["success"] is False

    assert backend.delete(f"/api/graph/delete/{north_graph}").status_code == 200
    assert backend.delete(f"/api/graph/delete/{north_graph}").status_code == 404
    assert backend.get(f"/api/graph/data/{north_graph}").status_code == 404
    assert episodes(north_graph) == []
    assert graph_data(south_graph) == south_data

    rebuilt = finish(build(north)["task_id"])["result"]["graph_id"]
    assert rebuilt != north_graph
    reset = success(backend.post(project_url + "/reset"))
    assert reset["status"] == "ontology_generated"
    assert reset["graph_id"] is None
    assert episodes(rebuilt) == []
    assert graph_data(south_graph) == south_data
    assert backend.delete(project_url).status_code == 200
    assert backend.delete(project_url).status_code == 404
    assert not (state / "zep-attempts.txt").exists()
