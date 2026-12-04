from ..utils.llm_client import LLMClient
from ..utils.locale import get_language_instruction


SCENARIO_SYSTEM_PROMPT = """You write starting scenarios for social simulations.

Create a plausible hypothetical setting for the objective in the user message.
Introduce fictional people or groups, describe the relationships between them,
and establish the relevant events or changes they will respond to. Describe
the starting conditions before any simulated reactions. Treat details you
introduce as assumptions so they can be distinguished from the objective.

Return a JSON object with one "scenario" field containing 3 to 5 short paragraphs.
"""


class ScenarioGenerationError(RuntimeError):
    """The configured model did not return a usable scenario."""


def generate_scenario(simulation_requirement: str) -> str:
    messages = [
        {"role": "system", "content": f"{SCENARIO_SYSTEM_PROMPT}\n{get_language_instruction()}"},
        {"role": "user", "content": simulation_requirement},
    ]
    try:
        result = LLMClient().chat_json(messages=messages)
    except Exception as error:
        raise ScenarioGenerationError("Scenario model request failed") from error

    scenario = result.get("scenario")
    if not isinstance(scenario, str) or not scenario.strip():
        raise ScenarioGenerationError("Scenario model returned no usable text")
    return scenario.strip().replace("\r\n", "\n").replace("\r", "\n")
