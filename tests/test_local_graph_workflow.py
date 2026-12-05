"""Exercise Civilization and the real private Graphiti API across process restarts."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from hashlib import sha256
import json
import os
from pathlib import Path
from runpy import run_path
from secrets import token_hex
import socket
import sqlite3
import subprocess
import sys
from time import monotonic, sleep
from uuid import NAMESPACE_URL, uuid5

import httpx
import psutil
import pytest

from app.services.text_processor import TextProcessor

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "scripts" / "graph-local-fixture.py"
FIXTURE_CONSTANTS = run_path(str(FIXTURE))
REPORT_QUESTION = FIXTURE_CONSTANTS["REPORT_QUESTION"]
GENERATED_SCENARIO = FIXTURE_CONSTANTS["GENERATED_SCENARIO"]
SCENARIO_PROMPTS = FIXTURE_CONSTANTS["SCENARIO_PROMPTS"]
OASIS_POST = FIXTURE_CONSTANTS["OASIS_POST"]
NETWORK_ATTEMPTS = FIXTURE_CONSTANTS["NETWORK_ATTEMPTS"]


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
def servers(tmp_path, request):
    required = os.environ.get("GRAPH_WORKFLOW_REQUIRED") == "1"
    if not os.environ.get("GRAPH_WORKFLOW_NEO4J_URI") and not required:
        pytest.skip("Supply GRAPH_WORKFLOW_NEO4J_URI for a disposable Neo4j instance")
    variables = (
        "GRAPH_WORKFLOW_NEO4J_URI", "GRAPH_WORKFLOW_SERVICE_PYTHON",
        "GRAPH_WORKFLOW_NEO4J_PASSWORD_FILE",
    )
    missing = [name for name in variables if not os.environ.get(name)]
    if missing:
        pytest.fail("Missing disposable workflow configuration: " + ", ".join(missing))
    uri, service_python, password_name = (os.environ[name] for name in variables)
    service_python = Path(service_python).absolute()
    assert service_python.is_file()
    assert service_python.parent != Path(sys.executable).parent, "Use a separate Graphiti environment"
    password_file = Path(password_name).resolve(strict=True)
    oasis = getattr(request, "param", None) == "oasis"
    token_file = tmp_path / "fixture-token"
    token_file.write_text(token_hex(32), encoding="ascii")
    service_port, backend_port = loopback_port(), loopback_port()
    while service_port == backend_port:
        backend_port = loopback_port()
    service_url = f"http://127.0.0.1:{service_port}"
    backend_url = f"http://127.0.0.1:{backend_port}"
    processes = []

    def start(command, component, endpoint, *, env=None, cwd=ROOT):
        log_path = tmp_path / f"{component}.log"
        with log_path.open("ab") as log:
            process = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT, cwd=cwd, env=env)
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
        args = ["--state", str(tmp_path), "--token-file", str(token_file)]
        start([
            service_python, FIXTURE, "service", *args, "--port", str(service_port),
            "--bolt-uri", uri, "--password-file", str(password_file),
        ], "service", service_url + "/ready")
        start([
            sys.executable, FIXTURE, "backend", *args, "--port", str(backend_port),
            "--service-port", str(service_port), *([] if oasis else ["--synthetic-simulation"]),
        ], "backend", backend_url + "/health")

    def frontend():
        port = loopback_port()
        url = f"http://127.0.0.1:{port}"
        start([
            "node", ROOT / "frontend/node_modules/vite/bin/vite.js", "--host", "127.0.0.1",
            "--port", str(port), "--strictPort", "--no-open",
        ], "frontend", url, cwd=ROOT / "frontend", env={**os.environ, "VITE_API_BASE_URL": backend_url})
        return url

    try:
        restart()
        with httpx.Client(base_url=backend_url, trust_env=False, timeout=15) as backend:
            with httpx.Client(base_url=service_url, trust_env=False, timeout=15) as service:
                yield backend, service, restart, stop, tmp_path, frontend
    finally:
        stop()
        attempts = tmp_path / NETWORK_ATTEMPTS
        if attempts.exists():
            pytest.fail(attempts.read_text(encoding="utf-8"))


def success(response):
    assert response.status_code == 200, response.text
    assert response.json()["success"] is True, response.text
    return response.json()["data"]


def test_legacy_copy_can_fail_retry_and_roll_back_without_changing_original(servers):
    backend, _, restart, _, state, _ = servers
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
    archived_markdown = '# 已保存的报告\n\n> "研究团队建立了合作关系。"'
    (reports / "report_fixture_saved.json").write_text(json.dumps({
        "report_id": "report_fixture_saved", "simulation_id": simulation.name,
        "graph_id": legacy_graph, "status": "completed",
        "simulation_requirement": "Discuss the synthetic collaboration.",
        "markdown_content": archived_markdown,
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
    assert success(backend.get("/api/report/report_fixture_saved"))["markdown_content"] == archived_markdown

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


def test_two_project_upload_restart_resume_and_delete(servers):
    backend, service, restart, stop, state, _ = servers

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


    profile_prompts = [json.loads(line) for line in (state / "profile-prompts.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(profile_prompts) == 3
    north_evidence = next(edge["fact"] for edge in north_data["edges"] if edge["invalid_at"] is None)
    south_evidence = next(edge["fact"] for edge in south_data["edges"] if edge["invalid_at"] is None)
    north_history = next(edge["fact"] for edge in north_data["edges"] if edge["invalid_at"] is not None)
    assert north_evidence != south_evidence
    assert all(north_evidence in prompt and south_evidence not in prompt for prompt in profile_prompts)
    assert all("mathematician" in prompt and org["name"] in prompt for prompt in profile_prompts)

    assert backend.post("/api/report/generate", json={"simulation_id": simulation_id}).status_code == 409
    started = success(backend.post("/api/simulation/start", json={"simulation_id": simulation_id}))
    assert started["graph_memory_update_enabled"] is False
    wait_until(lambda: success(backend.get(path + "/run-status"))["runner_status"] == "completed")
    closed = success(backend.post("/api/simulation/close-env", json={"simulation_id": simulation_id}))
    assert closed["result"]["fixture_closed"] is True
    assert success(backend.get(path + "/run-status"))["runner_status"] == "completed"
    assert sorted(episodes(north_graph), key=lambda row: row["uuid"]) == sorted(
        recovered, key=lambda row: row["uuid"],
    )
    pending_report = success(backend.post("/api/report/generate", json={"simulation_id": simulation_id}))

    def completed_report():
        response = backend.get(f"/api/report/{pending_report['report_id']}")
        if response.status_code == 404:
            return None
        report = success(response)
        assert report["status"] != "failed", report
        return report if report["status"] == "completed" else None

    report = wait_until(completed_report)
    report_logs = success(backend.get(f"/api/report/{report['report_id']}/agent-log"))["logs"]
    [planning] = [entry for entry in report_logs if entry["action"] == "planning_complete"]
    assert planning["details"]["outline"]["title"] == "Synthetic report"
    assert any(entry["action"] == "report_complete" for entry in report_logs)
    chat = success(backend.post("/api/report/chat", json={
        "simulation_id": simulation_id, "message": REPORT_QUESTION,
    }))
    assert north_evidence in report["markdown_content"]
    assert chat["response"] == north_evidence
    assert chat["sources"] == [REPORT_QUESTION]
    assert south_evidence not in report["markdown_content"]
    report_prompts = [
        json.loads(line)
        for line in (state / "report-prompts.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    outline_prompt, findings_evidence, outcomes_evidence, chat_evidence = report_prompts
    assert outline_prompt.startswith("Simulation conditions:")
    for section_evidence in (findings_evidence, outcomes_evidence):
        assert section_evidence.startswith("Observation from quick_search:")
        assert "Observation from panorama_search:" in section_evidence
        assert "Observation from insight_forge:" in section_evidence
    assert chat_evidence.startswith(f"[quick_search result]\nSearch query: {REPORT_QUESTION}\n")
    assert all(north_evidence in prompt and south_evidence not in prompt for prompt in report_prompts)
    assert north_history not in outline_prompt and north_history not in chat_evidence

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


def test_three_source_modes_reach_report_with_the_same_objective(servers):
    backend, service, restart, _, state, _ = servers
    upload = "Ada Example collaborates with the Synthetic Observatory on a North survey."
    pasted = "Ada Example collaborates with the Synthetic Observatory on a South survey."
    sources = {
        "upload": "\n\n=== notice.txt ===\n" + upload,
        "text": pasted,
        "prompt": GENERATED_SCENARIO,
    }

    def finished_task(task_id):
        def terminal():
            result = success(backend.get(f"/api/graph/task/{task_id}"))
            return result if result["status"] in {"failed", "completed"} else None

        return wait_until(terminal)

    finished_reports = set()
    for mode, source in sources.items():
        form = [("source_type", (None, mode)), ("simulation_requirement", (None, REPORT_QUESTION))]
        if mode == "upload":
            form.append(("files", ("notice.txt", upload.encode(), "text/plain")))
        elif mode == "text":
            form.append(("source_text", (None, source)))

        created = success(backend.post("/api/graph/ontology/generate", files=form))
        project_id = created["project_id"]
        project_url = f"/api/graph/project/{project_id}"
        project = success(backend.get(project_url))
        assert project["source_type"] == mode
        assert project["simulation_requirement"] == REPORT_QUESTION
        assert project.get("source_text") == (None if mode == "upload" else source)
        raw_path = state / "projects" / project_id / "extracted_text.txt"
        assert raw_path.read_text(encoding="utf-8") == source

        scenario_log = state / SCENARIO_PROMPTS
        if mode == "prompt":
            (state / "fail-next-append").touch()
            build = success(backend.post("/api/graph/build", json={"project_id": project_id}))
            assert finished_task(build["task_id"])["status"] == "failed"
            restart()
            reopened = success(backend.get(project_url))
            assert reopened["source_text"] == source
            assert reopened["simulation_requirement"] == REPORT_QUESTION
        else:
            assert not scenario_log.exists()

        build = success(backend.post("/api/graph/build", json={"project_id": project_id}))
        if mode == "prompt":
            assert build["resumed"] is True
        task = finished_task(build["task_id"])
        assert task["status"] == "completed", task
        graph_id = task["result"]["graph_id"]
        episodes = service.get(f"/fixture/episodes/{graph_id}")
        episodes.raise_for_status()
        assert [episode["content"] for episode in episodes.json()] == [source]
        graph = success(backend.get(f"/api/graph/data/{graph_id}"))
        assert {node["name"] for node in graph["nodes"]} == {"Ada Example", "Synthetic Observatory"}
        facts = [edge["fact"] for edge in graph["edges"] if edge["invalid_at"] is None]
        assert facts

        simulation = success(backend.post("/api/simulation/create", json={"project_id": project_id}))
        simulation_id = simulation["simulation_id"]
        path = f"/api/simulation/{simulation_id}"
        pending = success(backend.post("/api/simulation/prepare", json={
            "simulation_id": simulation_id, "entity_types": ["Person"], "parallel_profile_count": 1,
        }))
        prepared = finished_task(pending["task_id"])
        assert prepared["status"] == "completed", prepared
        assert prepared["result"]["entities_count"] == 1
        config = success(backend.get(path + "/config"))
        assert config["simulation_requirement"] == REPORT_QUESTION
        assert config["graph_id"] == graph_id
        for platform in ("twitter", "reddit"):
            profiles = success(backend.get(path + "/profiles", params={"platform": platform}))
            assert [profile["name"] for profile in profiles["profiles"]] == ["Ada Example"]

        success(backend.post("/api/simulation/start", json={"simulation_id": simulation_id, "max_rounds": 1}))
        wait_until(lambda: success(backend.get(path + "/run-status"))["runner_status"] == "completed")
        success(backend.post("/api/simulation/close-env", json={"simulation_id": simulation_id}))

        report = success(backend.post("/api/report/generate", json={"simulation_id": simulation_id}))

        def completed_report():
            response = backend.get(f"/api/report/{report['report_id']}")
            if response.status_code == 404:
                return None
            data = success(response)
            assert data["status"] != "failed", data
            return data if data["status"] == "completed" else None

        completed = wait_until(completed_report)
        assert any(fact in completed["markdown_content"] for fact in facts)
        finished_reports.add(completed["report_id"])

    assert len(finished_reports) == len(sources)
    assert [json.loads(line) for line in scenario_log.read_text(encoding="utf-8").splitlines()] == [REPORT_QUESTION]


def test_local_run_waits_for_activity_on_both_platforms(servers):
    backend, service, restart, _, state, _ = servers

    def build(region):
        filename = f"graph-collaboration-{region}.txt"
        project_id = success(backend.post(
            "/api/graph/ontology/generate",
            data={"simulation_requirement": "Discuss synthetic activity.", "project_name": region},
            files={"files": (filename, (ROOT / "tests" / "fixtures" / filename).read_bytes(), "text/plain")},
        ))["project_id"]
        result = success(backend.post("/api/graph/build", json={"project_id": project_id}))
        task_url = f"/api/graph/task/{result['task_id']}"
        wait_until(lambda: success(backend.get(task_url))["status"] in {"completed", "failed"})
        task = success(backend.get(task_url))
        assert task["status"] == "completed", task
        return project_id, task["result"]["graph_id"]

    def prepare_fixture(simulation_id, project_id, graph_id, hold_rounds_open=False):
        directory = state / "simulations" / simulation_id
        directory.mkdir(parents=True)
        (directory / "state.json").write_text(json.dumps({
            "simulation_id": simulation_id, "project_id": project_id,
            "graph_id": graph_id, "status": "ready", "config_generated": True,
        }), encoding="utf-8")
        (directory / "simulation_config.json").write_text(json.dumps({
            "hold_rounds_open": hold_rounds_open,
        }), encoding="utf-8")
        (directory / "reddit_profiles.json").write_text("[]", encoding="utf-8")
        (directory / "twitter_profiles.csv").write_text("", encoding="utf-8")
        return directory

    def start(simulation_id, enabled, platform="parallel", **extra):
        return backend.post("/api/simulation/start", json={
            "simulation_id": simulation_id, "enable_graph_memory_update": enabled, "platform": platform, **extra,
        })

    def status(simulation_id):
        return success(backend.get(f"/api/simulation/{simulation_id}/run-status"))

    def report(simulation_id):
        return backend.post("/api/report/generate", json={"simulation_id": simulation_id})

    def close(simulation_id):
        return success(backend.post("/api/simulation/close-env", json={"simulation_id": simulation_id, "timeout": 10}))

    def episodes(graph_id):
        response = service.get(f"/fixture/episodes/{graph_id}")
        response.raise_for_status()
        return response.json()

    def activity(graph_id):
        return [row for row in episodes(graph_id) if row["activity"]]

    def checkpoint(graph_id):
        response = service.post("/v1/ingestion/status", headers={
            "Authorization": f"Bearer {(state / 'fixture-token').read_text(encoding='ascii')}",
        }, json={"graph_id": graph_id, "payload": {}})
        response.raise_for_status()
        return response.json()

    north, north_graph = build("north")
    south, south_graph = build("south")
    documents = checkpoint(north_graph)
    north_dir = prepare_fixture("sim_north", north, north_graph)
    south_dir = prepare_fixture("sim_south", south, south_graph, hold_rounds_open=True)
    disabled_dir = prepare_fixture("sim_disabled", south, south_graph)
    prepare_fixture("sim_failed", south, south_graph)
    pause = state / "pause-activity-sim_north-reddit"
    lost_reply = state / "lose-activity-reply-sim_north-twitter"
    pause.touch()
    stop_pause = state / "pause-activity-sim_south-reddit"
    stop_pause.touch()
    lost_reply.touch()

    assert success(start("sim_north", True))["graph_memory_update_enabled"] is True
    assert success(start("sim_south", True, "reddit"))["graph_memory_update_enabled"] is True
    wait_until((state / "activity-reached-sim_north-reddit").exists)
    wait_until(lambda: status("sim_north")["runner_status"] == "stopping")
    wait_until((south_dir / "fixture-actions-emitted").exists)
    assert not lost_reply.exists()
    assert len(activity(north_graph)) == 1
    pending = report("sim_north")
    assert pending.status_code == 409 and pending.json()["ingestion_pending"] is True
    assert backend.post(f"/api/graph/project/{north}/reset").status_code == 409
    assert backend.delete(f"/api/graph/delete/{north_graph}").status_code == 409
    assert backend.delete(f"/api/graph/project/{north}").status_code == 409
    wait_until((state / "activity-reached-sim_south-reddit").exists)
    with ThreadPoolExecutor(max_workers=1) as pool:
        stopped = pool.submit(backend.post, "/api/simulation/stop", json={"simulation_id": "sim_south"})
        wait_until(lambda: status("sim_south")["runner_status"] == "stopping")
        assert not stopped.done()
        assert activity(south_graph) == []
        assert backend.post(f"/api/graph/project/{south}/reset").status_code == 409
        stop_pause.unlink()
        assert success(stopped.result(timeout=20))["runner_status"] == "stopped"
    south_activity = activity(south_graph)
    assert len(south_activity) == 1 and south_activity[0]["description"].endswith("on reddit")
    assert "sim_south" in south_activity[0]["description"]
    assert not (south_dir / "twitter").exists()

    pause.unlink()
    wait_until(lambda: status("sim_north")["runner_status"] == "completed")
    assert status("sim_north")["graph_memory_incomplete"] is False
    north_activity = activity(north_graph)
    assert len(north_activity) == 2
    for row in north_activity:
        platform = row["description"].rsplit(" ", 1)[-1]
        action = json.loads((north_dir / platform / "actions.jsonl").read_text(encoding="utf-8").splitlines()[0])
        assert datetime.fromisoformat(row["event_time"]) == datetime.fromisoformat(action["timestamp"])
        assert f"Synthetic {platform} activity" in row["content"]
        assert row["uuid"] != south_activity[0]["uuid"]
    assert {row["description"].rsplit(" ", 1)[-1] for row in north_activity} == {"twitter", "reddit"}
    assert checkpoint(north_graph) == documents
    env_status = north_dir / "env_status.json"
    assert json.loads(env_status.read_text(encoding="utf-8"))["status"] == "alive"
    admitted = success(report("sim_north"))
    assert admitted["status"] == "generating"

    def completed_activity_report():
        response = backend.get(f"/api/report/{admitted['report_id']}")
        if response.status_code == 404:
            return None
        result = success(response)
        assert result["status"] != "failed", result
        return result if result["status"] == "completed" else None

    completed = wait_until(completed_activity_report)
    assert "Ada Example" in completed["markdown_content"]
    report_prompts = (state / "report-prompts.jsonl").read_text(encoding="utf-8")
    assert all(episode["uuid"] in report_prompts for episode in north_activity)
    interview = success(backend.post("/api/simulation/interview", json={
        "simulation_id": "sim_north", "agent_id": 1, "platform": "reddit",
        "prompt": "What happened?", "timeout": 10,
    }))
    assert interview["result"] == {"platform": "reddit", "response": "Synthetic interview response"}
    assert status("sim_north")["runner_status"] == "completed"

    assert success(start("sim_disabled", False, "twitter"))["graph_memory_update_enabled"] is False
    wait_until(lambda: status("sim_disabled")["runner_status"] == "completed")
    assert status("sim_disabled")["twitter_actions_count"] == 3
    assert activity(south_graph) == south_activity
    assert close("sim_disabled")["result"]["fixture_closed"] is True

    # Keep the first run's end marker on disk. The second run emits new
    # actions but has not reached its own end when the monitor reads them.
    (disabled_dir / "fixture-actions-emitted").unlink()
    (disabled_dir / "simulation_config.json").write_text(
        '{"hold_rounds_open": true}', encoding="utf-8",
    )

    def restart_disabled():
        response = start("sim_disabled", False, "twitter")
        if response.status_code == 400 and "force" in response.text.lower():
            return None
        return success(response)

    assert wait_until(restart_disabled)["graph_memory_update_enabled"] is False
    wait_until((disabled_dir / "fixture-actions-emitted").exists)
    wait_until(lambda: status("sim_disabled")["twitter_actions_count"] > 0)
    rerun = status("sim_disabled")
    assert rerun["runner_status"] == "running"
    assert rerun["twitter_actions_count"] == 3
    assert rerun["twitter_completed"] is False
    stopped_disabled = backend.post("/api/simulation/stop", json={"simulation_id": "sim_disabled"})
    assert success(stopped_disabled)["runner_status"] == "stopped"
    assert activity(south_graph) == south_activity

    (state / "fail-activity-sim_failed-reddit").touch()
    assert success(start("sim_failed", True))["graph_memory_update_enabled"] is True
    wait_until(lambda: status("sim_failed")["runner_status"] == "failed")
    assert status("sim_failed")["graph_memory_incomplete"] is True
    assert "graph_timeout" in status("sim_failed")["error"]
    failed_report = report("sim_failed")
    assert failed_report.status_code == 409 and failed_report.json()["recoverable"] is True
    retry = start("sim_failed", True, force=True)
    assert retry.status_code == 409 and retry.json()["recoverable"] is True
    assert len(activity(south_graph)) == 2

    # The FAILED status is published before the runner closes the OASIS
    # interview subprocess. Let it finish before simulating a Flask restart.
    failed_pid = status("sim_failed")["process_pid"]
    wait_until(lambda: not psutil.pid_exists(failed_pid))
    restart()
    before_close = status("sim_north")
    stopped_orphan = backend.post("/api/simulation/stop", json={"simulation_id": "sim_north"})
    assert success(stopped_orphan)["runner_status"] == "completed"
    assert status("sim_north")["completed_at"] == before_close["completed_at"]
    assert json.loads((north_dir / "env_status.json").read_text(encoding="utf-8"))["status"] == "stopped"
    assert status("sim_failed")["runner_status"] == "failed"
    retry = start("sim_failed", False, force=True)
    assert retry.status_code == 409 and retry.json()["recoverable"] is True
    assert report("sim_failed").status_code == 409
    # Recover after restarting Flask and Graphiti. The failed simulation wrote
    # only its Twitter action. The earlier, unrelated run must stay untouched.
    before = status("sim_failed")
    assert before["graph_sync"] == dict(total=2, committed=1, pending=1, writing=False, can_resume=True)
    (state / "fail-activity-sim_failed-reddit").unlink()
    pause = state / "pause-activity-sim_failed-reddit"
    pause.touch()
    resume = "/api/simulation/sim_failed/resume-graph-sync"
    resumed = backend.post(resume)
    assert resumed.status_code == 202, resumed.text
    wait_until((state / "activity-reached-sim_failed-reddit").exists)
    assert status("sim_failed")["runner_status"] == "stopping"
    assert status("sim_failed")["graph_sync"]["writing"] is True
    assert backend.post(resume).status_code == 409
    assert report("sim_failed").status_code == 409
    assert backend.post(f"/api/graph/project/{south}/reset").status_code == 409
    pause.unlink()
    wait_until(lambda: status("sim_failed")["runner_status"] != "stopping")
    after = status("sim_failed")
    assert after["runner_status"] == "completed", after["error"]
    assert after["started_at"] == before["started_at"]
    assert after["graph_sync"] == dict(total=2, committed=2, pending=0, writing=False, can_resume=False)
    assert not after["graph_memory_incomplete"]
    assert len(activity(south_graph)) == 3
    assert backend.post(resume).status_code == 409
    assert backend.post(f"/api/graph/project/{south}/reset").status_code == 200
    assert episodes(south_graph) == []
    assert sorted(activity(north_graph), key=lambda row: row["uuid"]) == sorted(
        north_activity, key=lambda row: row["uuid"],
    )


@pytest.mark.parametrize("servers", ["oasis"], indirect=True)
def test_installed_oasis_posts_and_drains_before_ipc_shutdown(servers):
    backend, service, _, _, state, _ = servers
    filename = "graph-collaboration-north.txt"
    document = (ROOT / "tests" / "fixtures" / filename).read_bytes()
    project = success(backend.post("/api/graph/ontology/generate", data={
        "simulation_requirement": REPORT_QUESTION,
    }, files={"files": (filename, document, "text/plain")}))
    build = success(backend.post("/api/graph/build", json={"project_id": project["project_id"]}))

    def completed_task(task_id):
        def terminal():
            task = success(backend.get(f"/api/graph/task/{task_id}"))
            assert task["status"] != "failed", task
            return task["result"] if task["status"] == "completed" else None

        return wait_until(terminal)

    graph_id = completed_task(build["task_id"])["graph_id"]
    simulation = success(backend.post("/api/simulation/create", json={"project_id": project["project_id"]}))
    sim_id = simulation["simulation_id"]
    prepare = success(backend.post("/api/simulation/prepare", json={
        "simulation_id": sim_id, "entity_types": ["Person"], "parallel_profile_count": 1,
    }))
    assert completed_task(prepare["task_id"])["status"] == "ready"

    directory = state / "simulations" / sim_id
    env_status = directory / "env_status.json"

    def status():
        return success(backend.get(f"/api/simulation/{sim_id}/run-status"))

    def environment(expected):
        try:
            return json.loads(env_status.read_text(encoding="utf-8"))["status"] == expected
        except (FileNotFoundError, json.JSONDecodeError):
            return False

    started = success(backend.post("/api/simulation/start", json={
        "simulation_id": sim_id, "platform": "parallel", "max_rounds": 1,
        "enable_graph_memory_update": True,
    }))
    assert started["graph_memory_update_enabled"] is True

    def completed_run():
        run = status()
        assert run["runner_status"] != "failed", (run, (directory / "simulation.log").read_text(encoding="utf-8"))
        return run if run["runner_status"] == "completed" else None

    try:
        run = wait_until(completed_run)
        assert run["graph_memory_incomplete"] is False
        episodes = service.get(f"/fixture/episodes/{graph_id}")
        episodes.raise_for_status()
        activity = [row for row in episodes.json() if row["activity"]]
        assert len(activity) == 2
        assert len({row["uuid"] for row in activity}) == 2

        for platform in ("twitter", "reddit"):
            # Start from OASIS' SQLite trace and end at the durable Graphiti episode.
            db_path = directory / f"{platform}_simulation.db"
            assert db_path.is_file()
            with sqlite3.connect(db_path) as connection:
                [trace] = connection.execute("SELECT info FROM trace WHERE action = 'create_post'").fetchall()
                post = json.loads(trace[0])
                assert post["content"] == OASIS_POST
                assert connection.execute("SELECT content FROM post WHERE post_id = ?", (post["post_id"],)).fetchone() == (OASIS_POST,)
            rows = [
                json.loads(line) for line in
                (directory / platform / "actions.jsonl").read_text(encoding="utf-8").splitlines()
            ]
            [action] = [row for row in rows if row.get("action_type") == "CREATE_POST"]
            assert action["agent_name"] == "Ada Example"
            assert action["action_args"]["content"] == OASIS_POST
            assert action["action_args"]["post_id"] == post["post_id"]
            assert sum(row.get("event_type") == "simulation_end" for row in rows) == 1
            logged_time = datetime.fromisoformat(action["timestamp"])
            assert logged_time.utcoffset() == timedelta(0)
            [episode] = [row for row in activity if row["description"].endswith(f"on {platform}")]
            assert sim_id in episode["description"]
            assert OASIS_POST in episode["content"]
            assert datetime.fromisoformat(episode["event_time"]) == logged_time

        wait_until(lambda: environment("alive"))
        closed = success(backend.post("/api/simulation/close-env", json={"simulation_id": sim_id, "timeout": 10}))
        assert closed["success"] and closed["result"]["message"] and closed["timestamp"]
        wait_until(lambda: environment("stopped"))
        assert status()["runner_status"] == "completed"
    finally:
        if not environment("stopped"):
            backend.post("/api/simulation/stop", json={"simulation_id": sim_id})


@pytest.mark.skipif(
    not any(os.environ.get(name) == "1" for name in ("GRAPH_WORKFLOW_BROWSER", "GRAPH_WORKFLOW_REQUIRED")),
    reason="Set GRAPH_WORKFLOW_BROWSER=1 to include the Chromium walkthrough",
)
def test_browser_walkthrough(servers):
    backend, service, _, _, state, start_frontend = servers
    subprocess.run(
        ["node", ROOT / "scripts/graph-browser-walkthrough.cjs"],
        env={
            **os.environ,
            "CIV_UI_URL": start_frontend(),
            "CIV_UI_API_URL": str(backend.base_url),
            "CIV_UI_GRAPH_URL": str(service.base_url),
            "CIV_UI_STATE": str(state),
            "CIV_UI_REPORT_QUESTION": REPORT_QUESTION,
        },
        cwd=ROOT, timeout=240, check=True,
    )
