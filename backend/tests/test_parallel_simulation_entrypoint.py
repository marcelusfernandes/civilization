import json
import os
from pathlib import Path
import subprocess
import sys

import pytest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "run_parallel_simulation.py"
# Run in a subprocess because the real entrypoint configures process-wide
# logging and Windows text encoding. Replace only the model and OASIS boundary.
STUB_OASIS = """
import asyncio
import json
import runpy
import sqlite3
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock

agent = object()
graph = SimpleNamespace(get_agents=lambda: [(0, agent)])

async def generate_graph(**kwargs):
    return graph

class Environment:
    def __init__(self, database_path):
        self.database_path = database_path

    async def reset(self):
        with sqlite3.connect(self.database_path) as db:
            db.execute("CREATE TABLE trace (user_id INTEGER, action TEXT, info TEXT)")

    async def step(self, actions):
        with sqlite3.connect(self.database_path) as db:
            db.execute("INSERT INTO trace VALUES (0, 'create_post', ?)",
                       (json.dumps({"content": "Executed synthetic post"}),))

    async def close(self):
        pass

sys.modules["camel.models"] = SimpleNamespace(ModelFactory=object())
sys.modules["camel.types"] = SimpleNamespace(ModelPlatformType=object())
sys.modules["oasis"] = SimpleNamespace(
    ActionType=MagicMock(), DefaultPlatformType=MagicMock(),
    LLMAction=object, ManualAction=object,
    generate_twitter_agent_graph=generate_graph, generate_reddit_agent_graph=generate_graph,
    make=lambda database_path, **kwargs: Environment(database_path),
)
sys.argv = sys.argv[1:]
entrypoint = runpy.run_path(sys.argv[0])["main"]
entrypoint.__globals__.update(
    create_model=lambda *args, **kwargs: object(),
    get_active_agents_for_round=lambda *args: [(0, agent)],
)
asyncio.run(entrypoint())
"""


@pytest.mark.parametrize("platform", [None, "twitter", "reddit"])
def test_production_entrypoint_records_actions_with_strict_trace(tmp_path, platform):
    config = tmp_path / "simulation_config.json"
    config.write_text("{}", encoding="utf-8")
    (tmp_path / "twitter_profiles.csv").touch()
    (tmp_path / "reddit_profiles.json").touch()
    flags = [f"--{platform}-only"] if platform else []
    result = subprocess.run(
        [
            sys.executable, "-c", STUB_OASIS, str(SCRIPT), "--config", str(config),
            "--no-wait", "--max-rounds", "20", "--strict-action-log", *flags,
        ],
        env={**os.environ, "PYTHON_DOTENV_DISABLED": "true", "PYTHONIOENCODING": "utf-8"},
        capture_output=True, text=True, encoding="utf-8", timeout=30,
    )
    assert result.returncode == 0, result.stderr + result.stdout
    simulation_log = (tmp_path / "simulation.log").read_text(encoding="utf-8")
    assert "Round 20/20" in simulation_log
    assert "Simulation finished!" in simulation_log
    for name in ("twitter", "reddit"):
        log = tmp_path / name / "actions.jsonl"
        if platform and name != platform:
            assert not log.exists()
            continue
        records = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
        actions = [record for record in records if "action_type" in record]
        assert [action["action_args"]["content"] for action in actions] == ["Executed synthetic post"] * 20
        assert records[-1]["event_type"] == "simulation_end"
        assert f"[{name.title()}] Environment closed" in simulation_log


@pytest.mark.parametrize(
    "arguments",
    [
        ("-c", "import oasis"),
        (str(SCRIPT), "--help"),
        (str(SCRIPT.with_name("run_twitter_simulation.py")), "--help"),
        (str(SCRIPT.with_name("run_reddit_simulation.py")), "--help"),
    ],
    ids=["import-oasis", "parallel-help", "twitter-help", "reddit-help"],
)
def test_installed_oasis_and_simulation_entrypoints(arguments):
    result = subprocess.run(
        [sys.executable, "-X", "utf8", *arguments],
        env={**os.environ, "PYTHON_DOTENV_DISABLED": "true"},
        capture_output=True, text=True, encoding="utf-8", timeout=60,
    )
    assert result.returncode == 0, result.stderr + result.stdout
    if arguments[-1] == "--help":
        assert "--config" in result.stdout
        assert "Path to the configuration file" in result.stdout


@pytest.mark.parametrize("platform", ["parallel", "twitter", "reddit"])
def test_simulation_entrypoint_reports_missing_config(tmp_path, platform):
    script = SCRIPT.with_name(f"run_{platform}_simulation.py")
    config = tmp_path / "missing.json"
    result = subprocess.run(
        [sys.executable, "-X", "utf8", str(script), "--config", str(config)],
        env={**os.environ, "PYTHON_DOTENV_DISABLED": "true"},
        capture_output=True, text=True, encoding="utf-8", timeout=60,
    )
    assert result.returncode == 0, result.stderr
    assert f"Error: Configuration file not found: {config}" in result.stdout
    assert "Simulation process exited" in result.stdout


def test_parallel_entrypoint_reports_interview_error_and_accepts_shutdown(tmp_path):
    config = tmp_path / "simulation_config.json"
    config.write_text("{}", encoding="utf-8")
    (tmp_path / "twitter_profiles.csv").touch()
    commands = tmp_path / "ipc_commands"
    commands.mkdir()
    for index, (command, args) in enumerate([
        ("interview", {"agent_id": 0, "prompt": "What happened?", "platform": "reddit"}),
        ("close_env", {}),
    ]):
        path = commands / f"{command}.json"
        path.write_text(json.dumps({
            "command_id": command,
            "command_type": command,
            "args": args,
        }), encoding="utf-8")
        os.utime(path, (1_700_000_000 + index, 1_700_000_000 + index))

    result = subprocess.run(
        [
            sys.executable, "-c", STUB_OASIS, str(SCRIPT), "--config", str(config),
            "--twitter-only", "--max-rounds", "1",
        ],
        env={**os.environ, "PYTHON_DOTENV_DISABLED": "true", "PYTHONIOENCODING": "utf-8"},
        capture_output=True, text=True, encoding="utf-8", timeout=30,
    )

    assert result.returncode == 0, result.stderr + result.stdout
    responses = tmp_path / "ipc_responses"
    interview = json.loads((responses / "interview.json").read_text(encoding="utf-8"))
    assert interview["status"] == "failed"
    assert interview["error"] == "reddit platform is unavailable"
    assert "Interview failed: agent_id=0, platform=reddit" in result.stdout
    shutdown = json.loads((responses / "close_env.json").read_text(encoding="utf-8"))
    assert shutdown["status"] == "completed"
    assert shutdown["result"]["message"] == "Environment is shutting down"
    assert list(commands.iterdir()) == []
