# Civilization

[English](README.md) · [中文](README-ZH.md) · [License](LICENSE)

Civilization simulates how people and organizations might respond to a change. Describe what you want to explore in **Simulation Requirement** and choose a source on the home page.

- **Upload files** accepts PDF, Markdown and plain text.
- **Paste text** uses a passage you supply directly.
- **Generate a scenario** needs only your simulation requirement. An additional model call creates hypothetical starting conditions and saves them under **AI-generated assumptions**.

Select **Start Engine**. The ontology step shows the objective with the saved passage or assumptions. Reopening the project or retrying its graph build uses the same saved source.

For example, supply a proposed fare change and ask *How would commuters, transit operators and local businesses respond during the first 48 hours?* Compare what the simulated agents post, read the report and interview individual agents. The results describe a possible scenario and depend on the source material and model.

![Civilization home screen with the simulation setup form](static/image/civilization-en.png)

## How a simulation works

1. The language model defines the types of entities and relationships to extract. Graphiti builds a knowledge graph from the source text and stores it in Neo4j.
2. Civilization uses the graph to generate agent profiles, initial posts and a schedule.
3. [OASIS](https://github.com/camel-ai/oasis) runs simulated Twitter and Reddit environments. The enabled-by-default setting beside the round limit saves successful actions to the project graph so the report can retrieve them. Turn it off to run without adding this run’s actions to the graph.
4. The report agent searches the graph and can interview participants to write a report.
5. You can ask follow-up questions about the report or speak with individual agents while their simulation environment is available.

The [synthetic consumer panel proposal](docs/synthetic-consumers.md) describes a research workflow for comparing private purchase choices with responses after social exposure.

## Local setup

Use Node.js 22.12 or later in the 22.x series, npm, Python 3.11 and uv. Run the following commands from the repository root.

```sh
git clone https://github.com/marcelusfernandes/civilization.git
cd civilization
[ -e .env ] || cp .env.example .env
```

In PowerShell, use `if (-not (Test-Path .env)) { Copy-Item .env.example .env }` for the last command. Edit the local `.env` before starting the services.

| Setting | Purpose |
| --- | --- |
| `LLM_API_KEY` | API key for a provider with an OpenAI-compatible chat endpoint |
| `LLM_BASE_URL` | Base URL supplied by the provider |
| `LLM_MODEL_NAME` | Model identifier supported by that endpoint |
| `LLM_BOOST_API_KEY`, `LLM_BOOST_BASE_URL`, `LLM_BOOST_MODEL_NAME` | Optional second provider for the Reddit side of parallel runs. Leave all three commented out to use the main provider for both platforms. |

Neo4j stores the graph locally. The application uses its chat model for ontology, simulation and reports. Graphiti uses separately configured generation and embedding endpoints, which may be hosted externally. Source text and simulated activity can be sent to those model services. Use material you have permission to share. Start with a small number of rounds to check usage and cost.

Start Neo4j and the private graph service using the [native setup instructions](docs/graph/private-runtime.md#native-development).

```sh
uv sync --project backend --python 3.11 --locked
npm ci
npm ci --prefix frontend
npm run dev
```

Open [Civilization](http://localhost:3000) and check the [backend health endpoint](http://localhost:5001/health). Use the language selector in the header to switch between English and Chinese. To run the two services separately, use `npm run frontend` and `npm run backend`.

## Docker

Configure the model endpoints and secret files using the [Compose setup](docs/graph/private-runtime.md#docker-compose). Run `docker compose up --build -d --wait` to start the app, Graphiti and Neo4j. The app exposes ports 3000 and 5001 and keeps local project data in `backend/uploads`. Run `docker compose down` to stop the services while keeping the data. See [backup and recovery](docs/graph/local-neo4j.md#backup-and-restore) and [legacy project recovery](docs/graph/legacy-recovery.md).

The [image workflow](.github/workflows/docker-image.yml) publishes `ghcr.io/marcelusfernandes/civilization` on a tag push or a manual publish from the default branch. Local builds work before the first image is published.

## Development

| Command | What it checks |
| --- | --- |
| `npm run build` | Vue production build |
| `uv run --project backend python -m pytest backend/tests tests -q` | Backend behavior and repository tooling |
| `uv run --project backend python scripts/star_history.py check` | Local chart data and generated SVGs |

The [Star History workflow](.github/workflows/update-star-history.yml) records this repository’s aggregate star count on the first and sixteenth of each month. Automated pull requests require GitHub Actions permission to create pull requests. A maintainer reviews and merges them.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="static/image/star-history-dark.svg">
  <img alt="Civilization star history" src="static/image/star-history-light.svg" width="640">
</picture>

## License and credits

Civilization is an independent adaptation distributed under the original [GNU AGPL version 3](LICENSE). The [initial import](https://github.com/marcelusfernandes/civilization/commit/1a554d1cc83094f4e4c6e7d18e6eeca94b5a5c18) credits the original project and its contributors. The December 4, 2026 adaptation updates the branding, documentation, packaging and GitHub workflows. The simulation engine uses OASIS from the CAMEL-AI team. The chart retains its [third-party notices](.github/star-history/THIRD_PARTY_NOTICES.md).
