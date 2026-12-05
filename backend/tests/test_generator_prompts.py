import json
from types import SimpleNamespace

import pytest

from app.services import oasis_profile_generator, simulation_config_generator
from app.services.entity_reader import EntityNode


NAME = "São Paulo 读书会"
SOURCE = "São Paulo 读书会 opens a new branch in 東京."
OBJECTIVE = "Simulate the response to the new branch."


def completion(result):
    return SimpleNamespace(choices=[
        SimpleNamespace(message=SimpleNamespace(content=json.dumps(result)), finish_reason="stop"),
    ])


@pytest.mark.parametrize("entity_type, gender", [("Person", "female"), ("Organization", "other")])
def test_profile_prompt_and_output_keep_source_details(monkeypatch, entity_type, gender):
    calls = []

    def complete(_client, **kwargs):
        calls.append(kwargs)
        return completion({
            "bio": "A library account.", "persona": SOURCE, "age": 30, "gender": gender,
            "country": "Brazil", "profession": "Library services", "interested_topics": ["Books"],
        })

    monkeypatch.setattr(oasis_profile_generator, "create_chat_completion", complete)
    entity = EntityNode("node-1", NAME, [entity_type], SOURCE, {"location": "東京"})
    generator = oasis_profile_generator.OasisProfileGenerator(api_key="synthetic")
    profile = generator.generate_profile_from_entity(entity, user_id=7)

    call, = calls
    system, user = [message["content"] for message in call["messages"]]
    assert "Return valid JSON" in system
    assert "Please respond in English." in user
    assert "Entity attributes:" in user
    assert 'country: A country name in English, such as "China".' in user
    assert "中国" not in user
    assert NAME in user and SOURCE in user and '"location": "東京"' in user
    assert call["temperature"] == 0.7
    assert "max_tokens" not in call
    assert (profile.user_id, profile.name, profile.persona, profile.gender, profile.country) == (
        7, NAME, SOURCE, gender, "Brazil",
    )


def test_profile_fallback_stays_in_english(monkeypatch, tmp_path):
    def fail(*args, **kwargs):
        raise RuntimeError("Synthetic provider unavailable")

    monkeypatch.setattr(oasis_profile_generator, "create_chat_completion", fail)
    monkeypatch.setattr(oasis_profile_generator.time, "sleep", lambda _delay: None)
    entity = EntityNode("node-1", NAME, ["Organization"], "", {})
    generator = oasis_profile_generator.OasisProfileGenerator(api_key="synthetic")
    profile = generator.generate_profile_from_entity(entity, user_id=5)
    assert (profile.name, profile.country, profile.gender, profile.age) == (NAME, "China", "other", 30)
    assert profile.bio == f"Official account of {NAME}."

    profile.country = ""
    profile.gender = "机构"
    path = tmp_path / "profiles.json"
    generator.save_profiles([profile], str(path), platform="reddit")
    saved, = json.loads(path.read_text(encoding="utf-8"))
    assert (saved["user_id"], saved["name"], saved["country"], saved["gender"]) == (
        5, NAME, "China", "other",
    )


def test_config_prompts_and_response_keep_schedule_and_agent_ids(monkeypatch):
    calls = []
    results = iter([
        {"total_simulation_hours": 36, "minutes_per_round": 30},
        {"initial_posts": [{"content": SOURCE, "poster_type": "Organization"}]},
        {"agent_configs": [{"agent_id": 0, "stance": "observer", "active_hours": [8, 9]}]},
    ])

    def complete(_client, **kwargs):
        calls.append(kwargs)
        return completion(next(results))

    monkeypatch.setattr(simulation_config_generator, "create_chat_completion", complete)
    generator = simulation_config_generator.SimulationConfigGenerator(api_key="synthetic")
    entity = EntityNode("node-1", NAME, ["Organization"], SOURCE, {})
    config = generator.generate_config("sim-1", "project-1", "graph-1", OBJECTIVE, SOURCE, [entity])

    time, event, agent = [call["messages"][1]["content"] for call in calls]
    assert "UTC+8 schedule as a reference" in time
    assert "## Source material" in time and SOURCE in time
    assert "## Available entity types and examples" in event
    assert "poster_type" in event and NAME in event and SOURCE in event
    assert "## Entity list" in agent and SOURCE in agent
    assert all("Please respond in English." in call["messages"][0]["content"] for call in calls)
    assert all(call["temperature"] == 0.7 and "max_tokens" not in call for call in calls)
    assert config.time_config.total_simulation_hours == 36
    assert config.time_config.minutes_per_round == 30
    assert config.event_config.initial_posts[0]["poster_type"] == "Organization"
    assert config.event_config.initial_posts[0]["poster_agent_id"] == 0
    assert config.agent_configs[0].entity_name == NAME
    assert config.agent_configs[0].entity_uuid == "node-1"
    assert config.agent_configs[0].stance == "observer"
    assert config.agent_configs[0].active_hours == [8, 9]


def test_config_fallback_uses_existing_schedule_in_english(monkeypatch):
    def fail(*args, **kwargs):
        raise RuntimeError("Synthetic provider unavailable")

    monkeypatch.setattr(simulation_config_generator.SimulationConfigGenerator, "_call_llm_with_retry", fail)
    generator = simulation_config_generator.SimulationConfigGenerator(api_key="synthetic")
    entity = EntityNode("node-1", NAME, ["Student"], SOURCE, {})
    config = generator.generate_config("sim-1", "project-1", "graph-1", OBJECTIVE, SOURCE, [entity])

    assert config.time_config.peak_hours == [19, 20, 21, 22]
    assert config.time_config.minutes_per_round == 60
    assert "Using the default schedule for China (one hour per round)." in config.generation_reasoning
    assert config.event_config.initial_posts == []
    assert config.agent_configs[0].agent_id == 0
    assert config.agent_configs[0].active_hours == [8, 9, 10, 11, 12, 13, 18, 19, 20, 21, 22, 23]
