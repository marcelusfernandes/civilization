# Private Graphiti runtime

Set `GRAPH_PROVIDER=graphiti` to build and inspect new Civilization graphs without Zep credentials. The private runtime owns Graphiti 0.32.1 and Neo4j driver 5.28.4 in the separate `graph-service/uv.lock`. The OASIS backend keeps its existing Python environment.

Use the [legacy project recovery page](legacy-recovery.md) to inspect saved
reports and create a new local copy from retained source.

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

The service has no host port in Compose. It shares the default application network with Flask and reaches Neo4j on the graph network. To run the application in Compose, set `GRAPH_PROVIDER=graphiti` and `GRAPH_SERVICE_URL=http://graph-service:8000` in the application's `.env`. Copy the value of `.graph-service-token` into `GRAPH_SERVICE_TOKEN` and configure the app's ontology model through the existing `LLM_*` variables. Remove the example `ZEP_API_KEY` setting for a graph-only environment. Run `docker compose --profile graph-runtime up --build -d --wait` to start the application and both graph services. To stop the runtime and keep the local database volume, run `docker compose --profile graph-runtime stop graph-service neo4j`.

For native development, start Neo4j as documented, set the generation and embedding settings in the shell, and set `GRAPH_NEO4J_URI=bolt://127.0.0.1:7687`, `GRAPH_NEO4J_PASSWORD_FILE` and `GRAPH_SERVICE_TOKEN_FILE` to the absolute paths of the two secret files. From the repository root, run:

```sh
uv sync --project graph-service --python 3.11 --locked
uv run --locked --directory graph-service python -m civilization_graph
```

Set `GRAPH_PROVIDER=graphiti` and `GRAPH_SERVICE_URL=http://127.0.0.1:8000` for the Flask process. Set `GRAPH_SERVICE_TOKEN_FILE` to the token's absolute file path or set `GRAPH_SERVICE_TOKEN` to its value. Start Flask and Vite with `npm run dev` after installing the app dependencies. The service binds IPv4 loopback by default. Only the Compose container entrypoint binds all interfaces. Use a single graph service process per database and do not publish its port. Readiness waits for the driver's index bootstrap and checks Neo4j connectivity. It doesn't probe the model endpoints or spend model credits.

## Project behavior

The app saves the graph ID and provider before ingesting the first chunk. Open
the project again to continue a build interrupted by an application restart.
Use **Retry graph build** after a failed task. The service validates the saved
manifest and resumes from its last committed episode. Retry with the original
chunk settings. A force rebuild deletes the old graph and uses a fresh ID.

All graph data stays in the project's Neo4j scope. Ontology generation and
Graphiti extraction still call the configured model endpoints. Local graphs
support entity browsing and simulation preparation, including Twitter and
Reddit profiles. Prepared local simulations can append activity to Graphiti.
Local reports and follow-up chat retrieve evidence from the simulation's
project graph. Reports require a completed or stopped run with settled graph
memory. Graph facts keep their episode references and business validity dates.
Panorama search labels invalidated and expired facts separately. Interviews use
the selected simulation's live OASIS environment.
Existing Zep references continue to require `ZEP_API_KEY` for graph operations.
Reset or deletion keeps a legacy reference if the necessary Cloud operation
fails. The provider of a previously built project is retained after reset.

The inspector uses `GET /api/graph/data/{graph_id}`. Reset through
`POST /api/graph/project/{project_id}/reset` to retain the upload and
ontology. Send `DELETE /api/graph/delete/{graph_id}` to delete just the graph
or `DELETE /api/graph/project/{project_id}` to delete the project and graph.
The delete routes return 404 for an already removed reference. Active builds,
readers, reports and simulations can block conflicting operations with 409.
Run one Flask process for lifecycle coordination, which uses in-process locks.

## Simulation memory

Send `enable_graph_memory_update: true` to `POST /api/simulation/start` to
write successful OASIS actions from the selected platforms to the project's
graph. The default is false. Activity uses the logged UTC timestamp and
identifies its simulation, run and platform. Document ingestion keeps its own
checkpoint. A retry of an activity write reconciles the same durable episode
UUID, even if the first response was lost after committing.

When the rounds end or the simulation stops, the run stays in `stopping`
until the final graph writes settle. During the drain, report generation,
graph reset and graph deletion return a conflict. A successful run can keep
its environment available for interviews. Use `POST /api/simulation/close-env`
with the simulation ID to release that environment without changing the
completed run status.

Each simulation has a bounded in-memory queue. The worker makes at most three
attempts per activity and the runner allows up to two minutes for the final
drain. If an activity cannot be queued, retried or drained, the run becomes `failed` and
its run status includes `graph_memory_incomplete: true`. Once the worker has
stopped, reset or delete the graph, rebuild from the project's source, and
prepare a simulation against the new graph ID. Retrying start or stop on the
failed run cannot make its partial graph successful. If Flask restarted during
the run, stop the simulation before resetting its graph. A surviving OASIS
environment can close through its simulation-specific IPC when it is ready.

## Synthetic walkthrough

Use an empty worktree without a real `.env` and a disposable Neo4j instance.
Generate both the disposable Neo4j password and graph service bearer token as shown above. Set `NEO4J_BOLT_PORT=17687`
and `NEO4J_HTTP_PORT=17474` in the shell and run
`docker compose -p civilization-graph-fixture up -d --wait neo4j`. Use
the same Compose project and ports each time. For a parallel run, choose a
different Compose project, unused ports and a different fixture state directory.

Install the locked dependencies for the app and graph service as described
above. From the repository root, run each command in a separate terminal.
The servers bind to loopback. The fixture uses deterministic model responses
with actual Graphiti ingestion, graph reads and writes against Neo4j.

```sh
uv run --project graph-service --locked python scripts/graph-local-fixture.py service --state .graph-fixture --port 18000 --bolt-uri bolt://127.0.0.1:17687
uv run --project backend --locked python scripts/graph-local-fixture.py backend --state .graph-fixture --port 15001 --service-port 18000
VITE_API_BASE_URL=http://127.0.0.1:15001 npm run dev --prefix frontend -- --host 127.0.0.1 --port 13000 --strictPort --open false
```

In PowerShell, set `$env:VITE_API_BASE_URL = 'http://127.0.0.1:15001'`
before the npm command. Set the two Neo4j port variables with
`$env:NEO4J_BOLT_PORT = '17687'` and `$env:NEO4J_HTTP_PORT = '17474'`
before the Compose command.

1. Open Civilization at [port 13000](http://127.0.0.1:13000/). Upload
   [the North document](../../tests/fixtures/graph-collaboration-north.txt).
   Enter a scenario such as “Discuss the synthetic collaboration” and start
   the project. Watch progress until the inspector draws **Ada Example** and
   **Synthetic Observatory** connected by **COLLABORATES_WITH**.
2. Save the browser's project URL and create a second project with
   [the South document](../../tests/fixtures/graph-collaboration-south.txt).
   Both projects have the same entity names, with distinct graph and node IDs.
3. Stop and restart both Python processes using the same ports, state directory
   and Neo4j volume. Reopen both project URLs and verify the graph still renders.
4. In the fixture state directory, create an empty file named
   `fail-next-append` before starting a fresh project to exercise **Retry graph build**.
   The fixture consumes the file on one request.
5. Use the graph delete or project reset endpoint against one project and
   reopen the other. Its graph remains available. The file
   `.graph-fixture/zep-attempts.txt` is created only if the Flask fixture
   attempts to create a Zep client.

For the automated upload, interrupted-build recovery, restart, reset and
isolation check, set these environment variables to your disposable database
and the Python interpreter inside the locked graph-service environment.

```sh
export GRAPH_WORKFLOW_NEO4J_URI=bolt://127.0.0.1:17687
export GRAPH_WORKFLOW_NEO4J_PASSWORD_FILE="$PWD/.neo4j-password"
export GRAPH_WORKFLOW_SERVICE_PYTHON="$PWD/graph-service/.venv/bin/python"
uv run --project backend --locked python -m pytest tests/test_local_graph_workflow.py -q
```

In PowerShell use `$env:` assignments and
`graph-service/.venv/Scripts/python.exe` for the interpreter. This test
launches the fixture processes on independent ports and checks the real
episode count before comparing UUIDs. The normal test suite skips it when
`GRAPH_WORKFLOW_NEO4J_URI` is unset.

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
