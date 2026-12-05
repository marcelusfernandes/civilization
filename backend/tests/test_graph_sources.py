import io
import re
from time import monotonic, sleep

import fitz
import pytest

from app import create_app
from app.api import graph as graph_api
from app.models.project import Project, ProjectManager
from app.services import scenario_generator
from app.services.ontology_generator import OntologyGenerator


ONTOLOGY_URL = "/api/graph/ontology/generate"
OBJECTIVE = "How will residents respond to the proposed change?"
SOURCE = "  明日开通。\n\nThe library opens a new branch on Saturday.  "


@pytest.fixture
def graph_app(tmp_path, monkeypatch):
    monkeypatch.setattr(ProjectManager, "PROJECTS_DIR", str(tmp_path / "projects"))
    ontology_inputs = []

    class Generator:
        def generate(self, **kwargs):
            ontology_inputs.append(kwargs)
            return {"entity_types": [], "edge_types": []}

    monkeypatch.setattr(graph_api, "OntologyGenerator", Generator)
    app = create_app()
    app.config.update(TESTING=True)
    return app, ontology_inputs


def post_ontology(client, data, locale="en"):
    return client.post(
        ONTOLOGY_URL, data=data, content_type="multipart/form-data",
        headers={"Accept-Language": locale},
    )


@pytest.mark.parametrize(
    "data, error",
    [
        ({}, "Enter a simulation requirement."),
        ({"simulation_requirement": " \n\t"}, "Enter a simulation requirement."),
        ({"simulation_requirement": " ", "source_type": "text", "source_text": SOURCE},
         "Enter a simulation requirement."),
        ({"simulation_requirement": " \n", "source_type": "prompt"},
         "Enter a simulation requirement."),
        ({"simulation_requirement": OBJECTIVE}, "Please upload at least one document file"),
        ({"simulation_requirement": OBJECTIVE, "source_type": "text"},
         "Paste some source text to continue."),
        ({"simulation_requirement": OBJECTIVE, "source_type": "text", "source_text": " \n\t"},
         "Paste some source text to continue."),
        ({"simulation_requirement": OBJECTIVE, "source_type": "upload", "source_text": SOURCE},
         "Please upload at least one document file"),
        ({"simulation_requirement": OBJECTIVE, "source_type": "other"},
         "Choose a supported source type (upload, text, or prompt)."),
    ],
)
def test_invalid_source_does_not_create_project(graph_app, data, error):
    app, ontology_inputs = graph_app
    response = post_ontology(app.test_client(), data)

    assert response.status_code == 400
    assert response.json == {"success": False, "error": error}
    assert ontology_inputs == []
    assert ProjectManager.list_projects() == []


def test_blank_text_error_falls_back_to_english(graph_app):
    app, _ = graph_app
    response = post_ontology(app.test_client(), {
        "simulation_requirement": OBJECTIVE,
        "source_type": "text",
        "source_text": "　",
    }, locale="zh")

    assert response.status_code == 400
    assert response.json["error"] == "Paste some source text to continue."


def test_large_text_request_returns_a_validation_error(graph_app):
    app, ontology_inputs = graph_app
    app.config.update(MAX_FORM_MEMORY_SIZE=2048)
    response = post_ontology(app.test_client(), {
        "simulation_requirement": OBJECTIVE,
        "source_type": "text",
        "source_text": "a" * 4096,
    })

    assert response.status_code == 413
    assert "request is too large" in response.json["error"]
    assert ontology_inputs == []
    assert ProjectManager.list_projects() == []


@pytest.mark.parametrize("include_inactive_file", [False, True])
def test_pasted_text_is_used_for_ontology_build_and_reopen(
    graph_app, monkeypatch, include_inactive_file,
):
    app, ontology_inputs = graph_app
    client = app.test_client()
    form = {
        "simulation_requirement": OBJECTIVE,
        "source_type": "text",
        "source_text": SOURCE.replace("\n", "\r\n"),
    }
    if include_inactive_file:
        form["files"] = (io.BytesIO(b"Inactive upload"), "unused.txt")

    response = post_ontology(client, form)
    assert response.status_code == 200
    saved = response.json["data"]
    project_id = saved["project_id"]
    assert saved["source_text"] == SOURCE
    assert saved["simulation_requirement"] == OBJECTIVE
    assert saved["total_text_length"] == len(SOURCE)
    assert saved["source_type"] == "text"
    assert saved["files"] == ProjectManager.get_project_files(project_id) == []
    assert ontology_inputs == [{
        "document_texts": [SOURCE],
        "simulation_requirement": OBJECTIVE,
        "additional_context": None,
        "hypothetical": False,
    }]

    build_inputs = []

    def build_local_graph(client, ontology, chunks, *, project_id, on_progress):
        build_inputs.append((project_id, ontology, chunks))
        return {"node_count": 0, "edge_count": 0}

    monkeypatch.setattr(graph_api, "_local_graph_client", lambda graph_id: graph_id)
    monkeypatch.setattr(graph_api, "build_local_graph", build_local_graph)
    reopened_client = create_app().test_client()
    build = reopened_client.post("/api/graph/build", json={"project_id": project_id})
    assert build.status_code == 200
    task_url = f'/api/graph/task/{build.json["data"]["task_id"]}'
    deadline = monotonic() + 5
    while True:
        task = reopened_client.get(task_url).json["data"]
        if task["status"] in ("completed", "failed") or monotonic() >= deadline:
            break
        sleep(0.01)
    assert task["status"] == "completed", task
    assert build_inputs == [(project_id, saved["ontology"], [SOURCE])]

    reopened = reopened_client.get(f"/api/graph/project/{project_id}").json["data"]
    assert reopened["source_type"] == "text"
    assert reopened["source_text"] == SOURCE
    assert reopened["simulation_requirement"] == OBJECTIVE
    assert reopened["status"] == "graph_completed"
    assert "source_text" not in reopened_client.get("/api/graph/project/list").json["data"][0]


@pytest.mark.parametrize("source_type", [None, "upload"])
def test_multipart_file_upload_remains_compatible(graph_app, source_type):
    app, ontology_inputs = graph_app
    with fitz.open() as pdf:
        pdf.new_page().insert_text((72, 72), "PDF source")
        pdf_content = pdf.tobytes()

    form = {
        "simulation_requirement": OBJECTIVE,
        "additional_context": "Analyze the first week.",
        "files": [
            (io.BytesIO(pdf_content), "notice.pdf"),
            (io.BytesIO(b"# Markdown source"), "minutes.md"),
            (io.BytesIO(b"## Long Markdown extension"), "plan.markdown"),
            (io.BytesIO(b"Plain text source"), "note.txt"),
        ],
    }
    if source_type is not None:
        form["source_type"] = source_type
        form["source_text"] = "Inactive pasted passage."

    client = app.test_client()
    response = post_ontology(client, form)
    assert response.status_code == 200
    project = response.json["data"]
    assert project["source_type"] == "upload"
    assert [file["filename"] for file in project["files"]] == [
        "notice.pdf", "minutes.md", "plan.markdown", "note.txt",
    ]
    assert ontology_inputs == [{
        "document_texts": [
            "PDF source", "# Markdown source", "## Long Markdown extension", "Plain text source",
        ],
        "simulation_requirement": OBJECTIVE,
        "additional_context": "Analyze the first week.",
        "hypothetical": False,
    }]
    reopened = client.get(f'/api/graph/project/{project["project_id"]}').json["data"]
    assert "source_text" not in reopened


def test_existing_project_metadata_defaults_to_upload():
    assert Project.from_dict({"project_id": "proj_existing"}).source_type == "upload"


@pytest.mark.parametrize(
    "first_result, locale, error",
    [
        ({"scenario": " \n\t"}, "en",
         "The model couldn't generate a scenario. Try again or edit your simulation requirement."),
        ({}, "en",
         "The model couldn't generate a scenario. Try again or edit your simulation requirement."),
        ({"scenario": []}, "en",
         "The model couldn't generate a scenario. Try again or edit your simulation requirement."),
        (RuntimeError("private upstream details"), "zh",
         "The model couldn't generate a scenario. Try again or edit your simulation requirement."),
    ],
)
def test_scenario_failure_can_retry_with_same_objective(
    graph_app, monkeypatch, first_result, locale, error,
):
    app, ontology_inputs = graph_app
    scenario = "A neighborhood association plans a library opening.\n\nResidents will join a planning meeting."
    model_calls = []
    results = iter((first_result, {"scenario": scenario.replace("\n", "\r\n")}))

    class ScenarioModel:
        def chat_json(self, *, messages):
            model_calls.append(messages)
            result = next(results)
            if isinstance(result, Exception):
                raise result
            return result

    monkeypatch.setattr(scenario_generator, "LLMClient", ScenarioModel)
    client = app.test_client()
    form = {"source_type": "prompt", "simulation_requirement": OBJECTIVE}
    response = post_ontology(client, form, locale)

    assert response.status_code == 502
    assert response.json == {
        "success": False, "error": error, "code": "scenario_generation_failed",
    }
    assert ontology_inputs == []
    assert ProjectManager.list_projects() == []

    response = post_ontology(client, form, locale)
    assert response.status_code == 200
    saved = response.json["data"]
    assert saved["source_type"] == "prompt"
    assert saved["source_text"] == scenario
    assert saved["simulation_requirement"] == OBJECTIVE
    assert saved["files"] == []
    saved_project = client.get(f'/api/graph/project/{saved["project_id"]}').json["data"]
    assert saved_project["source_text"] == scenario
    assert saved_project["simulation_requirement"] == OBJECTIVE
    assert len(model_calls) == 2
    for messages in model_calls:
        assert messages[1] == {"role": "user", "content": OBJECTIVE}
        assert "hypothetical" in messages[0]["content"]
        assert "Please respond in English." in messages[0]["content"]
    assert ontology_inputs == [{
        "document_texts": [scenario],
        "simulation_requirement": OBJECTIVE,
        "additional_context": None,
        "hypothetical": True,
    }]



@pytest.mark.parametrize("source_type", ["upload", "text", "prompt"])
def test_source_flows_send_english_ontology_instructions(graph_app, monkeypatch, source_type):
    app, _ = graph_app
    calls = []
    objective = "How will residents of São Paulo respond?"
    context = "Focus on the first week."

    class SyntheticModel:
        def chat_json(self, *, messages, **kwargs):
            calls.append((messages, kwargs))
            if '"scenario" field' in messages[0]["content"]:
                return {"scenario": SOURCE.strip()}
            return {
                "entity_types": [{
                    "name": "library_board",
                    "attributes": [{"name": "focus_area", "type": "text", "description": "Area of focus"}],
                    "examples": ["图书馆委员会"],
                }],
                "edge_types": [{
                    "name": "works_with",
                    "source_targets": [{"source": "library_board", "target": "Person"}],
                }],
                "analysis_summary": "A library branch opening.",
            }

    monkeypatch.setattr(scenario_generator, "LLMClient", SyntheticModel)
    monkeypatch.setattr(graph_api, "OntologyGenerator", lambda: OntologyGenerator(SyntheticModel()))
    form = {"source_type": source_type, "simulation_requirement": objective, "additional_context": context}
    if source_type == "upload":
        form["files"] = (io.BytesIO(SOURCE.strip().encode("utf-8")), "source.txt")
    elif source_type == "text":
        form["source_text"] = SOURCE

    response = post_ontology(app.test_client(), form, locale="zh")
    assert response.status_code == 200

    assert len(calls) == (2 if source_type == "prompt" else 1)
    if source_type == "prompt":
        scenario_messages, _ = calls[0]
        assert "plausible hypothetical setting" in scenario_messages[0]["content"]
        assert "Please respond in English." in scenario_messages[0]["content"]
        assert scenario_messages[1] == {"role": "user", "content": objective}

    messages, settings = calls[-1]
    system, user = [message["content"] for message in messages]
    assert "Please respond in English." in system
    assert "Return exactly 10 entity types." in system
    assert ("eligible entities within the simulation" in system) == (source_type == "prompt")
    assert "## Source material" in user
    assert ("## Additional context" in user) == (source_type != "prompt")
    assert SOURCE.strip() in user
    assert objective in user
    assert (context in user) == (source_type != "prompt")
    assert not re.search(r"[\u3400-\u9fff]", system + user.replace(SOURCE.strip(), ""))
    assert settings["temperature"] == 0.3
    assert settings["max_tokens"] is None
    assert settings["max_attempts"] == 2

    ontology = response.json["data"]["ontology"]
    assert [entity["name"] for entity in ontology["entity_types"]] == [
        "LibraryBoard", "Person", "Organization",
    ]
    assert ontology["entity_types"][0]["attributes"][0]["name"] == "focus_area"
    assert ontology["entity_types"][0]["examples"] == ["图书馆委员会"]
    assert ontology["edge_types"][0]["name"] == "WORKS_WITH"
    assert ontology["edge_types"][0]["source_targets"] == [{"source": "LibraryBoard", "target": "Person"}]
