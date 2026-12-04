"""Loopback-only Civilization servers for a disposable synthetic graph walkthrough."""

import argparse
import asyncio
from contextvars import ContextVar
from copy import deepcopy
import json
import os
import re
from pathlib import Path
import sys
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
REPORT_QUESTION = "Which partnership took shape?"
ONTOLOGY = {
    "entity_types": [
        {"name": "Person", "description": "Individual", "attributes": [
            {"name": "role", "type": "text", "description": "Research role"},
        ]},
        {"name": "Organization", "description": "Organization", "attributes": [
            {"name": "sector", "type": "text", "description": "Research sector"},
        ]},
    ],
    "edge_types": [{
        "name": "COLLABORATES_WITH",
        "description": "Research collaboration",
        "source_targets": [{"source": "Person", "target": "Organization"}],
        "attributes": [{"name": "capacity", "type": "text", "description": "Capacity"}],
    }],
    "analysis_summary": "Synthetic collaboration fixture.",
}


def serve_backend(port: int, service_port: int, state: Path, token_file: Path):
    sys.path.insert(0, str(ROOT / "backend"))
    os.environ.update(
        GRAPH_PROVIDER="graphiti",
        GRAPH_SERVICE_URL=f"http://127.0.0.1:{service_port}",
        GRAPH_SERVICE_TOKEN="",
        GRAPH_SERVICE_TOKEN_FILE=str(token_file),
        LLM_API_KEY="synthetic",
        LLM_BASE_URL="http://127.0.0.1:1",
        FLASK_DEBUG="false",
    )
    for name in ("ZEP_API_KEY", "ZEP_API_URL"):
        os.environ.pop(name, None)

    from app import create_app
    from app.config import Config
    from app.models.project import ProjectManager
    from app.services.report_agent import ReportManager
    from app.utils import zep
    from app.utils.llm_client import LLMClient

    def reject_zep(*args, **kwargs):
        with (state / "zep-attempts.txt").open("a", encoding="utf-8") as log:
            log.write("Unexpected Zep client creation\n")
        raise AssertionError("Zep must not be used by the local fixture")

    zep.get_zep_client = reject_zep
    zep._cached_zep_client = reject_zep

    from app.services import oasis_profile_generator, simulation_config_generator
    from app.services.report_agent import ReportManager
    from app.services.simulation_manager import SimulationManager
    from app.services.simulation_runner import SimulationRunner
    def record_report_prompt(prompt):
        with (state / "report-prompts.jsonl").open("a", encoding="utf-8") as log:
            log.write(json.dumps(prompt) + "\n")

    def model_json(_client, *, messages, **_kwargs):
        prompt = messages[-1]["content"]
        if '"evidence_status"' in prompt:
            record_report_prompt(prompt)
            return {"title": "Synthetic report", "summary": "", "sections": [{"title": "Findings"}]}
        if REPORT_QUESTION in prompt and "sub_queries" in messages[0]["content"]:
            return {"sub_queries": ["Research alliance"]}
        return deepcopy(ONTOLOGY)

    def model_chat(_client, *, messages, **_kwargs):
        observations = [message["content"] for message in messages[2:] if message["role"] == "user"]
        chat = messages[1]["content"] == REPORT_QUESTION
        tools = ["quick_search"] if chat else ["quick_search", "panorama_search", "insight_forge"]
        if len(observations) < len(tools):
            return "<tool_call>" + json.dumps({
                "name": tools[len(observations)], "parameters": {"query": REPORT_QUESTION},
            }) + "</tool_call>"
        evidence = "\n".join(observations)
        record_report_prompt(evidence)
        match = re.search(r"^(.+) \[graph evidence ", evidence, re.MULTILINE)
        answer = match[1] if match else "No matching facts."
        return answer if chat else "Final Answer: " + answer

    LLMClient.chat_json = model_json
    LLMClient.chat = model_chat

    def profile_fixture(_client, *, messages, **kwargs):
        prompt = messages[-1]["content"]
        with (state / "profile-prompts.jsonl").open("a", encoding="utf-8") as log:
            log.write(json.dumps(prompt) + "\n")
        result = {"bio": "Synthetic profile bio", "persona": "Synthetic profile persona", "profession": "Researcher"}
        choice = SimpleNamespace(message=SimpleNamespace(content=json.dumps(result)), finish_reason="stop")
        return SimpleNamespace(choices=[choice])

    def config_fixture(self, prompt, _system_prompt):
        if '"total_simulation_hours"' in prompt:
            return {"total_simulation_hours": 36, "minutes_per_round": 60, "reasoning": "Synthetic schedule"}
        if '"initial_posts"' in prompt:
            return {"hot_topics": ["research"], "initial_posts": [], "reasoning": "Synthetic events"}
        return {"agent_configs": []}

    oasis_profile_generator.create_chat_completion = profile_fixture
    simulation_config_generator.SimulationConfigGenerator._call_llm_with_retry = config_fixture
    Config.UPLOAD_FOLDER = str(state / "uploads")
    ReportManager.REPORTS_DIR = str(state / "uploads" / "reports")
    Config.OASIS_SIMULATION_DATA_DIR = str(state / "simulations")
    ProjectManager.PROJECTS_DIR = str(state / "projects")
    ReportManager.REPORTS_DIR = str(state / "reports")
    SimulationManager.SIMULATION_DATA_DIR = str(state / "simulations")
    SimulationRunner.RUN_STATE_DIR = str(state / "simulations")
    if Config.ZEP_API_KEY is not None or Config.validate():
        raise RuntimeError(f"Invalid fixture configuration: {Config.validate()}")
    create_app().run(host="127.0.0.1", port=port, threaded=True, use_reloader=False)


def serve_graph(port: int, state: Path, bolt_uri: str, password_file: Path, token_file: Path):
    sys.path[:0] = [str(ROOT / "graph-service"), str(ROOT / "graph-service" / "tests")]
    os.environ["GRAPHITI_TELEMETRY_ENABLED"] = "false"

    import uvicorn
    from starlette.responses import JSONResponse
    from test_ingestion_neo4j import ExtractionClient, FixedEmbedder

    from civilization_graph import ingestion, reads
    from civilization_graph.runtime import GraphRuntime, create_graph
    from civilization_graph.server import create_app
    from civilization_graph.settings import Settings

    settings = Settings.from_env({
        "GRAPH_NEO4J_URI": bolt_uri,
        "GRAPH_NEO4J_PASSWORD_FILE": str(password_file),
        "GRAPH_SERVICE_TOKEN_FILE": str(token_file),
        "GRAPH_GENERATION_BASE_URL": "http://127.0.0.1:1/v1",
        "GRAPH_GENERATION_API_KEY": "synthetic",
        "GRAPH_GENERATION_MODEL": "synthetic-generation",
        "GRAPH_EMBEDDING_BASE_URL": "http://127.0.0.1:1/v1",
        "GRAPH_EMBEDDING_API_KEY": "synthetic",
        "GRAPH_EMBEDDING_MODEL": "synthetic-embedding",
        "GRAPH_EMBEDDING_DIMENSIONS": "1024",
    })

    scope = ContextVar("fixture_project_scope")

    class ScopedExtractionClient(ExtractionClient):
        async def _generate_response(self, messages, response_model, *args, **kwargs):
            result = await super()._generate_response(messages, response_model, *args, **kwargs)
            if response_model.__name__ == "ExtractedEdges":
                for edge in result["edges"]:
                    edge["fact"] += f" Project evidence {scope.get()}."
                historical = result["edges"][0]
                result["edges"].append(dict(
                    historical, fact=f"Ada Example advises the Synthetic Observatory. Project evidence {scope.get()}.",
                    valid_at="2025-01-01T00:00:00+00:00", invalid_at=None,
                ))
            elif response_model.__name__ == "BatchEdgeTimestamps":
                timestamps = result["timestamps"]
                result["timestamps"] = [
                    *timestamps, {"valid_at": "2025-01-01T00:00:00+00:00", "invalid_at": None},
                ]
            return result

    def factory(settings, resources):
        graph = create_graph(settings, resources)
        graph.clients.llm_client = ScopedExtractionClient()
        graph.clients.embedder = FixedEmbedder()
        return graph

    original_append = ingestion.append

    async def controlled_append(project, payload):
        fail_once = state / "fail-next-append"
        if fail_once.exists():
            fail_once.unlink()
            raise TimeoutError("Synthetic append timeout")
        pause = state / "pause-second-append"
        if payload["index"] == 1 and pause.exists():
            (state / "second-append-reached").touch()
            while pause.exists():
                await asyncio.sleep(0.1)
        token = scope.set(project.group_id)
        try:
            return await original_append(project, payload)
        finally:
            scope.reset(token)

    original_search = reads.search_hybrid

    async def controlled_search(project, payload):
        fail_once = state / "fail-next-search"
        if fail_once.exists():
            fail_once.unlink()
            raise TimeoutError("Synthetic search timeout")
        return await original_search(project, payload)

    ingestion.OPERATIONS["append"] = controlled_append
    reads.OPERATIONS["search_hybrid"] = controlled_search
    runtime = GraphRuntime(settings, factory)
    app = create_app(settings, runtime)

    async def episodes(request):
        project = runtime.for_project(request.path_params["graph_id"])
        rows, _, _ = await project.graph.driver.execute_query(
            "MATCH (e:Episodic {group_id: $group}) RETURN e.uuid AS uuid, e.content AS content",
            group=project.group_id,
        )
        return JSONResponse([dict(row) for row in rows])

    app.add_route("/fixture/episodes/{graph_id}", episodes)
    uvicorn.run(app, host="127.0.0.1", port=port)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("component", choices=["backend", "service"])
    parser.add_argument("--state", required=True, type=Path)
    parser.add_argument("--port", required=True, type=int)
    parser.add_argument("--service-port", type=int, default=18000)
    parser.add_argument("--bolt-uri", default="bolt://127.0.0.1:17687")
    parser.add_argument("--password-file", type=Path, default=ROOT / ".neo4j-password")
    parser.add_argument("--token-file", type=Path, default=ROOT / ".graph-service-token")
    args = parser.parse_args()
    if any((ROOT / name).exists() for name in (".env", "backend/.env", ".graph-service.env")):
        parser.error("Use a disposable worktree without application or graph runtime env files.")
    state = args.state.resolve()
    state.mkdir(parents=True, exist_ok=True)
    # The application config otherwise searches parent directories for .env.
    os.environ["PYTHON_DOTENV_DISABLED"] = "true"
    token_file = args.token_file.resolve()
    if args.component == "backend":
        serve_backend(args.port, args.service_port, state, token_file)
    else:
        serve_graph(args.port, state, args.bolt_uri, args.password_file.resolve(), token_file)


if __name__ == "__main__":
    main()
