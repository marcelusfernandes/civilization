# Private Graphiti runtime

Civilization's current workflow still uses Zep Cloud. The optional runtime owns Graphiti 0.32.1 and Neo4j driver 5.28.4 in the separate `graph-service/uv.lock`. The OASIS backend keeps its existing Python environment.

## Configure local development

Create the Neo4j password file described in [Local Neo4j](local-neo4j.md). Put a generated, printable ASCII bearer token of at least 32 characters in `.graph-service-token` beside it. For a disposable local setup, these commands generate both secrets without printing them. Run them in a fresh worktree with neither file present.

```sh
python -c 'from pathlib import Path; from secrets import token_hex; Path(".neo4j-password").open("x").write(token_hex(16)); Path(".graph-service-token").open("x").write(token_hex(32))'
```

Copy the graph generation and embedding examples from `.env.example` into a separate `.graph-service.env` at the repository root. Set each provider URL, key and model for your OpenAI-compatible endpoint. Generation expects structured JSON schema output. The embedding configuration must match the provider's native vector dimension on every response, and all callers sharing graph data must use the same embedding model and dimensions. Re-embed existing data before changing either setting. Default Graphiti search uses reciprocal rank fusion and needs no model-based ranker.

```sh
docker compose --profile graph-runtime up --build -d --wait graph-service
docker compose ps graph-service neo4j
```

The service has no host port in Compose. It shares the default application network with Flask and reaches Neo4j on the graph network. To prepare the Flask adapter for future calls, set `GRAPH_SERVICE_URL=http://graph-service:8000` and copy the value of `.graph-service-token` into `GRAPH_SERVICE_TOKEN` in the application's existing `.env`. The application and Neo4j-only start commands continue to work without the Graphiti service configuration. To stop the runtime and keep the local database volume, run `docker compose --profile graph-runtime stop graph-service neo4j`.

For native development, start Neo4j as documented, set the generation and embedding settings in the shell, and set `GRAPH_NEO4J_URI=bolt://127.0.0.1:7687`, `GRAPH_NEO4J_PASSWORD_FILE` and `GRAPH_SERVICE_TOKEN_FILE` to the absolute paths of the two secret files. From the repository root, run:

```sh
uv sync --project graph-service --python 3.11 --locked
uv run --locked --directory graph-service python -m civilization_graph
```

Set Flask's URL to `http://127.0.0.1:8000` and use an absolute token file path if using `GRAPH_SERVICE_TOKEN_FILE` in Flask. The service binds IPv4 loopback by default. Only the Compose container entrypoint binds all interfaces. Use a single graph service process per database and do not publish its port. Readiness waits for the driver's index bootstrap and checks Neo4j connectivity. It doesn't probe the model endpoints or spend model credits.

## Extend the internal interface

- Ingestion adds a named async function to `civilization_graph/ingestion.py`'s `OPERATIONS`. Reads use the registry in `civilization_graph/reads.py`. Each function takes `(project: ProjectGraph, payload: dict)` and returns a JSON object. No service routing changes are needed.
- Treat `project.group_id` as the sole Graphiti scope. It is derived from the opaque application graph ID. Pass it as `group_id` for Graphiti writes or in the one-element `group_ids` list for searches. Apply the same group to every lookup, traversal and deletion, including every endpoint when looking up relationships by UUID. Never derive scope from the operation payload.
- Flask callers should get the graph ID from the owning project. Construct `GraphServiceClient.from_config(current_app.config).for_project(graph_id)`, then use `.ingest(operation, payload)` or `.read(operation, payload)`. Pass the scoped client to background jobs without passing Flask's request context. Each call owns and closes its HTTP connection. The service owns the async database and model clients on its event loop.
- Requests use `POST /v1/ingestion/<operation>` or `POST /v1/reads/<operation>` with a bearer token and a JSON body containing `graph_id` and `payload`. Operation errors use an HTTP status and a stable `{"error":"code"}` body. Make write handlers safe to reconcile after client timeouts. The adapter does not retry requests.

The graph timeout settings are in seconds. Keep the Flask HTTP timeout above the graph operation timeout so that it can receive a structured timeout response. The service shuts down the driver and both model clients after Uvicorn drains requests.

## Run checks

```sh
uv run --locked --directory graph-service python -m pytest -q
```

The Neo4j integration checks are skipped unless `GRAPH_TEST_NEO4J_URI` is set. To include them, point that setting and `GRAPH_TEST_NEO4J_PASSWORD` at a fresh disposable Neo4j 5.26.34 instance. They initialize schema and check startup, shutdown and the full-text indexes. They use synthetic model settings and make no model API calls.
