# Civilization

[License](LICENSE)

Civilization simulates how people and organizations might respond to a change. Describe what you want to explore in **Simulation Requirement** and choose a source on the home page.

- **Upload files** accepts PDF, Markdown and plain text.
- **Paste text** uses a passage you supply directly.
- **Generate a scenario** needs only your simulation requirement. An additional model call creates hypothetical starting conditions and saves them under **AI-generated assumptions**.

Select **Start Engine**. The ontology step shows the objective with the saved passage or assumptions. Reopening the project or retrying its graph build uses the same saved source.

For example, supply a proposed fare change and ask *How would commuters, transit operators and local businesses respond during the first 48 hours?* Compare what the simulated agents post, read the report and interview individual agents. The results describe a possible scenario and depend on the source material and model.

![Civilization home page showing the three source options, the simulation requirement field and the Start Engine button](static/image/civilization-en.png)

## How a simulation works

1. The language model defines the types of entities and relationships to extract. Graphiti builds a knowledge graph from the source text and stores it in Neo4j.
2. Civilization uses the graph to generate agent profiles, initial posts and a schedule.
3. [OASIS](https://github.com/camel-ai/oasis) runs simulated Twitter and Reddit environments. The enabled-by-default setting beside the round limit saves successful actions to the project graph so the report can retrieve them. Turn it off to run without adding this run’s actions to the graph.
4. The report agent searches the graph and can interview participants to write a report.
5. You can ask follow-up questions about the report or speak with individual agents while their simulation environment is available.

The [synthetic consumer panel proposal](docs/synthetic-consumers.md) describes a research workflow for comparing private purchase choices with responses after social exposure.

## Local setup

Use Docker Compose 2.24 or later, Node.js 22.12 or later in the 22.x series, npm, Python 3.11 and uv.

```sh
git clone https://github.com/marcelusfernandes/civilization.git
cd civilization
```

Follow the [configuration instructions](docs/graph/private-runtime.md#configure-the-application-and-private-service) to set up the application model, Graphiti models and local credentials. Then follow [native development](docs/graph/private-runtime.md#native-development) to start Neo4j, Graphiti and the app.

The app and Graphiti can send source text or simulated activity to the configured model providers. Use material you have permission to share and start with a small number of rounds to check usage and cost.

Open [Civilization](http://localhost:3000) and check the [backend health endpoint](http://localhost:5001/health). To run the two services separately, use `npm run frontend` and `npm run backend`.

## Docker

Configure the model endpoints and secret files using the [Compose setup](docs/graph/private-runtime.md#docker-compose). Run `docker compose up --build -d --wait` to start the app, Graphiti and Neo4j. The app exposes ports 3000 and 5001 and keeps local project data in `backend/uploads`. Run `docker compose down` to stop the services while keeping the data. See [backup and recovery](docs/graph/local-neo4j.md#backup-and-restore) and [legacy project recovery](docs/graph/legacy-recovery.md).

The [image workflow](.github/workflows/docker-image.yml) publishes `ghcr.io/marcelusfernandes/civilization` on a tag push or a manual publish from the default branch. Local builds work before the first image is published.

## Development

| Command | What it checks |
| --- | --- |
| `npm run build` | Vue production build |
| `uv run --project backend --locked python -m pytest backend/tests tests -q` | Backend behavior and repository tooling |
| `uv run --project backend --locked python scripts/star_history.py check` | Local chart data and generated SVGs |

The [Star History workflow](.github/workflows/update-star-history.yml) records this repository’s aggregate star count on the first and sixteenth of each month. Automated pull requests require GitHub Actions permission to create pull requests. A maintainer reviews and merges them.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="static/image/star-history-dark.svg">
  <img alt="Civilization star history" src="static/image/star-history-light.svg" width="640">
</picture>

## License and credits

Civilization is an independent adaptation distributed under the original [GNU AGPL version 3](LICENSE). The [initial import](https://github.com/marcelusfernandes/civilization/commit/1a554d1cc83094f4e4c6e7d18e6eeca94b5a5c18) credits the original project and its contributors. The December 4, 2026 adaptation updates the branding, documentation, packaging and GitHub workflows. The simulation engine uses OASIS from the CAMEL-AI team. The chart retains its [third-party notices](.github/star-history/THIRD_PARTY_NOTICES.md).
