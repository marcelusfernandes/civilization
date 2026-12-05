"""Loopback-only Civilization servers for a disposable synthetic graph walkthrough."""

import argparse
import asyncio
from contextvars import ContextVar
from copy import deepcopy
import json
from importlib.util import find_spec
import os
import re
from pathlib import Path
from time import monotonic, sleep
import sys
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
REPORT_QUESTION = "Which partnership took shape?"
GENERATED_SCENARIO = (
    "Ada Example, a mathematician, collaborates with the Synthetic Observatory on a pilot survey.\n\n"
    "The observatory has offered its research team a shared telescope slot. Ada will coordinate "
    "the data collection, and the observatory will publish the pilot plans on Monday.\n\n"
    "The partnership starts with a draft schedule. The team has yet to decide how to divide telescope time."
)
SCENARIO_PROMPTS = "scenario-prompts.jsonl"
OASIS_POST = "Ada Example announces a synthetic partnership with the Synthetic Observatory."
NETWORK_ATTEMPTS = "fixture-external-network.jsonl"
LOOPBACK_HOSTS = {"127.0.0.1", "::1", "localhost"}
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


def restrict_network(state: Path):
    """Persist any attempt before blocking it, even if downstream code catches the error."""
    def audit(event, args):
        if event in {"socket.getaddrinfo", "socket.gethostbyname", "socket.gethostbyaddr"}:
            host = args[0]
        elif event in {"socket.connect", "socket.sendto"} and isinstance(args[1], tuple):
            host = args[1][0]
        else:
            return
        if isinstance(host, bytes):
            host = host.decode("ascii")
        if host is not None and host not in LOOPBACK_HOSTS:
            with (state / NETWORK_ATTEMPTS).open("a", encoding="utf-8") as log:
                log.write(json.dumps({"event": event, "host": host}) + "\n")
            raise RuntimeError(f"The synthetic fixture blocked external access: {host}")

    sys.addaudithook(audit)


def run_offline_oasis(state: Path):
    """Run the installed OASIS environments with a local recommender fixture."""
    restrict_network(state)
    sys.path.insert(0, str(ROOT / "backend" / "scripts"))
    import run_parallel_simulation
    import torch
    from camel.utils import token_counting
    from oasis.social_platform import recsys

    def tokenizer(texts, **_options):
        return {"input_ids": torch.tensor([[len(text)] for text in texts])}

    def embed(input_ids):
        vectors = torch.cat((input_ids.float(), torch.ones_like(input_ids).float()), dim=1)
        return SimpleNamespace(pooler_output=vectors)

    def recsys_model(model_type):
        assert model_type == "twhin-bert", model_type
        return tokenizer, embed

    recsys.get_recsys_model = recsys_model
    token_counting.get_model_encoding = lambda *_: SimpleNamespace(
        encode=lambda text, **_options: list(text.encode("utf-8")),
    )
    run_parallel_simulation.setup_signal_handlers()
    asyncio.run(run_parallel_simulation.main())


def run_synthetic_simulation(state: Path):
    """Emit deterministic OASIS-format actions and wait for a close command."""
    restrict_network(state)
    sys.path.insert(0, str(ROOT / "backend" / "scripts"))
    from action_logger import PlatformActionLogger

    parser = argparse.ArgumentParser()
    parser.add_argument("--config", required=True, type=Path)
    parser.add_argument("--twitter-only", action="store_true")
    parser.add_argument("--reddit-only", action="store_true")
    parser.add_argument("--max-rounds", type=int)
    parser.add_argument("--strict-action-log", action="store_true")
    args = parser.parse_args()
    directory = args.config.parent
    options = json.loads(args.config.read_text(encoding="utf-8"))
    loggers = []
    for platform, disabled in (("twitter", args.reddit_only), ("reddit", args.twitter_only)):
        if disabled:
            continue
        logger = PlatformActionLogger(platform, str(directory))
        loggers.append(logger)
        logger.log_action(1, 1, "Ada Example", "CREATE_POST", {"content": f"Synthetic {platform} activity"})
        logger.log_action(1, 1, "Ada Example", "DO_NOTHING")
        logger.log_action(1, 1, "Ada Example", "CREATE_POST", {"content": "Never executed"}, success=False)

    (directory / "fixture-actions-emitted").touch()
    finish = not options.get("hold_rounds_open", False)
    if finish:
        for logger in loggers:
            logger.log_simulation_end(1, 1)

    env_status = directory / "env_status.json"
    if finish:
        env_status.write_text('{"status":"alive"}', encoding="utf-8")
    deadline = monotonic() + 80
    while monotonic() < deadline:
        for path in (directory / "ipc_commands").glob("*.json"):
            try:
                command = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            closing = command["command_type"] == "close_env"
            if closing:
                result = {"fixture_closed": True}
            elif command["command_type"] == "interview":
                result = {
                    "platform": command["args"]["platform"],
                    "response": "Synthetic interview response",
                }
            else:
                continue
            response = directory / "ipc_responses" / path.name
            response.write_text(json.dumps({
                "command_id": command["command_id"], "status": "completed", "result": result,
            }), encoding="utf-8")
            if closing:
                env_status.write_text('{"status":"stopped"}', encoding="utf-8")
                return
        sleep(0.05)


def serve_backend(port: int, service_port: int, state: Path, token_file: Path, synthetic_simulation: bool):
    sys.path.insert(0, str(ROOT / "backend"))
    os.environ.update(
        GRAPH_SERVICE_URL=f"http://127.0.0.1:{service_port}",
        GRAPH_SERVICE_TOKEN="",
        GRAPH_SERVICE_TOKEN_FILE=str(token_file),
        LLM_API_KEY="synthetic",
        LLM_BASE_URL="http://127.0.0.1:1",
        FLASK_DEBUG="false",
    )
    from app import create_app
    from app.config import Config
    from app.models.project import ProjectManager
    from app.services.report_agent import ReportManager
    from app.utils.llm_client import LLMClient

    from app.services import oasis_profile_generator, simulation_config_generator
    from app.services.simulation_manager import SimulationManager
    from app.services.simulation_runner import SimulationRunner
    def record_report_prompt(prompt):
        with (state / "report-prompts.jsonl").open("a", encoding="utf-8") as log:
            log.write(json.dumps(prompt) + "\n")

    def model_json(_client, *, messages, **_kwargs):
        prompt = messages[-1]["content"]
        if '"scenario" field' in messages[0]["content"]:
            with (state / SCENARIO_PROMPTS).open("a", encoding="utf-8") as log:
                log.write(json.dumps(prompt) + "\n")
            fail_once = state / "fail-next-scenario"
            if fail_once.exists():
                fail_once.unlink()
                return {"scenario": " \n"}
            return {"scenario": GENERATED_SCENARIO}
        if '"evidence_status"' in prompt:
            record_report_prompt(prompt)
            return {
                "title": "Synthetic report",
                "summary": "Synthetic simulation findings.",
                "sections": [{"title": "Findings"}, {"title": "Projected Outcomes"}],
            }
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
            posts = [] if synthetic_simulation else [{"content": OASIS_POST, "poster_type": "Person"}]
            return {"hot_topics": ["research"], "initial_posts": posts, "reasoning": "Synthetic events"}
        return {"agent_configs": []}

    oasis_profile_generator.create_chat_completion = profile_fixture
    simulation_config_generator.SimulationConfigGenerator._call_llm_with_retry = config_fixture
    # Keep ReportAgent's log writers and ReportManager's readers under the same root.
    Config.UPLOAD_FOLDER = str(state)
    Config.OASIS_SIMULATION_DATA_DIR = str(state / "simulations")
    ProjectManager.PROJECTS_DIR = str(state / "projects")
    ReportManager.REPORTS_DIR = str(state / "reports")
    SimulationManager.SIMULATION_DATA_DIR = str(state / "simulations")
    SimulationRunner.RUN_STATE_DIR = str(state / "simulations")
    Config.OASIS_SIMULATION_DATA_DIR = SimulationRunner.RUN_STATE_DIR
    scripts = state / "fixture-scripts"
    scripts.mkdir(exist_ok=True)
    runner = "run_synthetic_simulation" if synthetic_simulation else "run_offline_oasis"
    (scripts / "run_parallel_simulation.py").write_text(
        "from pathlib import Path\n"
        "from runpy import run_path\n"
        f"run_path({str(Path(__file__).resolve())!r})[{runner!r}](Path({str(state)!r}))\n",
        encoding="utf-8",
    )
    SimulationRunner.SCRIPTS_DIR = str(scripts)
    if errors := Config.validate():
        raise RuntimeError(f"Invalid fixture configuration: {errors}")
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

    async def controlled_append_activity(project, payload):
        simulation_id = payload["simulation_id"]
        platform = payload["platform"]
        suffix = f"{simulation_id}-{platform}"
        pause = state / f"pause-activity-{suffix}"
        if pause.exists():
            (state / f"activity-reached-{suffix}").touch()
            while pause.exists():
                await asyncio.sleep(0.05)
        if (state / f"fail-activity-{suffix}").exists():
            raise TimeoutError("Synthetic activity timeout")
        token = scope.set(project.group_id)
        try:
            result = await ingestion.append_activity(project, payload)
        finally:
            scope.reset(token)
        lose_reply = state / f"lose-activity-reply-{suffix}"
        if lose_reply.exists():
            lose_reply.unlink()
            raise TimeoutError("Synthetic timeout after activity commit")
        return result

    ingestion.OPERATIONS["append"] = controlled_append
    ingestion.OPERATIONS["append_activity"] = controlled_append_activity
    reads.OPERATIONS["search_hybrid"] = controlled_search
    runtime = GraphRuntime(settings, factory)
    app = create_app(settings, runtime)

    async def episodes(request):
        project = runtime.for_project(request.path_params["graph_id"])
        rows, _, _ = await project.graph.driver.execute_query(
            "MATCH (e:Episodic {group_id: $group}) "
            "RETURN e.uuid AS uuid, e.content AS content, e.source_description AS description, "
            "toString(e.valid_at) AS event_time, e.activity_digest IS NOT NULL AS activity",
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
    parser.add_argument("--synthetic-simulation", action="store_true")
    parser.add_argument("--bolt-uri", default="bolt://127.0.0.1:17687")
    parser.add_argument("--password-file", type=Path, default=ROOT / ".neo4j-password")
    parser.add_argument("--token-file", type=Path, default=ROOT / ".graph-service-token")
    args = parser.parse_args()
    if any((ROOT / name).exists() for name in (".env", "backend/.env", ".graph-service.env")):
        parser.error("Use a disposable worktree without application or graph runtime env files.")
    state = args.state.resolve()
    state.mkdir(parents=True, exist_ok=True)
    # Isolate the fixture and its subprocesses from the operator's model and proxy configuration.
    for name in tuple(os.environ):
        if name.startswith(("ZEP_", "LLM_", "OPENAI_", "ANTHROPIC_", "AZURE_OPENAI_", "HF_", "HUGGING_FACE_")) or name.upper().endswith("_PROXY"):
            del os.environ[name]
    os.environ.update(
        PYTHON_DOTENV_DISABLED="true",
        HF_HUB_OFFLINE="1",
        TRANSFORMERS_OFFLINE="1",
        HF_HUB_DISABLE_TELEMETRY="1",
    )
    if any(find_spec(sdk) is not None for sdk in ("zep_cloud", "zep_python")):
        parser.error("The fixture requires an environment without a Zep SDK.")
    restrict_network(state)
    token_file = args.token_file.resolve()
    if args.component == "backend":
        serve_backend(args.port, args.service_port, state, token_file, args.synthetic_simulation)
    else:
        serve_graph(args.port, state, args.bolt_uri, args.password_file.resolve(), token_file)


if __name__ == "__main__":
    main()
