# Private Graphiti runtime

Civilization uses the private Graphiti runtime for new projects. The runtime
owns Graphiti 0.32.1 and Neo4j driver 5.28.4 in `graph-service/uv.lock`. The
OASIS backend keeps its separate Python environment.

Use the [legacy project recovery page](legacy-recovery.md) to inspect saved
reports and create a new local copy from retained source.

## Configure the application and private service

Use Docker Compose 2.24 or later for Neo4j. For native development also
install Node.js 22.12 or later in the 22.x series, Python 3.11 and uv. Run setup
commands from the repository root. See the [Chinese guide](setup-zh.md).

Create the example files only if they are missing.

```sh
[ -e .env ] || cp .env.example .env
[ -e .graph-service.env ] || cp .graph-service.env.example .graph-service.env
```

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
if (-not (Test-Path .graph-service.env)) { Copy-Item .graph-service.env.example .graph-service.env }
```

| File | Settings |
| --- | --- |
| `.env` | Set `LLM_BASE_URL`, `LLM_API_KEY` and `LLM_MODEL_NAME` for the OpenAI-compatible chat model used for ontology generation, simulation and reports. |
| `.graph-service.env` | Set `GRAPH_GENERATION_BASE_URL`, `GRAPH_GENERATION_API_KEY` and `GRAPH_GENERATION_MODEL` for an OpenAI-compatible chat endpoint that supports JSON Schema structured output. |
| `.graph-service.env` | Set `GRAPH_EMBEDDING_BASE_URL`, `GRAPH_EMBEDDING_API_KEY`, `GRAPH_EMBEDDING_MODEL` and `GRAPH_EMBEDDING_DIMENSIONS` for an OpenAI-compatible embeddings endpoint. Use the model’s native vector dimension and keep the same model and dimension for this database. Changing either requires rebuilding the graph or re-embedding existing data. |
| `.neo4j-password` | Password for the `neo4j` user. An existing database needs the password that initialized it. |
| `.graph-service-token` | Shared private bearer token for Flask and Graphiti. Use a printable non-space ASCII token of at least 32 characters. |

Neo4j stores graph data locally. The app and Graphiti send text or activity
to the configured model endpoints, which can be external. Use credentials valid
for each endpoint and model. Both endpoints can share a provider if it supports
both APIs.

For a new database, generate missing secrets using the Linux or PowerShell example below.
These commands create only missing files and print no credentials.
For an existing volume, restore its original password file first.

```sh
uv run --no-project --python 3.11 python - <<'PY'
from pathlib import Path
from secrets import token_hex

for name, size in ((".neo4j-password", 16), (".graph-service-token", 32)):
    try:
        with Path(name).open("x", encoding="ascii") as secret:
            secret.write(token_hex(size))
    except FileExistsError:
        pass
PY
```

```powershell
@'
from pathlib import Path
from secrets import token_hex

for name, size in ((".neo4j-password", 16), (".graph-service-token", 32)):
    try:
        with Path(name).open("x", encoding="ascii") as secret:
            secret.write(token_hex(size))
    except FileExistsError:
        pass
'@ | uv run --no-project --python 3.11 python -
```

Keep all four files private. The repository ignores them.

## Docker Compose

```sh
docker compose up --build -d --wait
docker compose ps
```

The services are `civilization`, `graph-service` and `neo4j`. Open
[Civilization](http://localhost:3000/) and check [Flask health](http://localhost:5001/health).
The application ports respond once Flask and Vite finish starting. Compose connects Flask to `http://graph-service:8000` and Graphiti to
`bolt://neo4j:7687`. It mounts both secret files where required. The graph
service has no published port. Neo4j’s host ports are IPv4 loopback only.

## Native development

Start Neo4j in Compose and leave it running while you develop.

```sh
docker compose up -d --wait neo4j
uv sync --project graph-service --python 3.11 --locked
```

In the graph service terminal, supply the local connection information, then
start Graphiti with the private environment file.

```sh
export GRAPH_NEO4J_URI=bolt://127.0.0.1:7687
export GRAPH_NEO4J_PASSWORD_FILE="$PWD/.neo4j-password"
export GRAPH_SERVICE_TOKEN_FILE="$PWD/.graph-service-token"
uv run --directory graph-service --locked --env-file ../.graph-service.env python -m civilization_graph
```

```powershell
$env:GRAPH_NEO4J_URI = 'bolt://127.0.0.1:7687'
$env:GRAPH_NEO4J_PASSWORD_FILE = Join-Path $PWD '.neo4j-password'
$env:GRAPH_SERVICE_TOKEN_FILE = Join-Path $PWD '.graph-service-token'
uv run --directory graph-service --locked --env-file ../.graph-service.env python -m civilization_graph
```

If you changed `NEO4J_BOLT_PORT`, use that port in `GRAPH_NEO4J_URI`. In a
second terminal, check [Graphiti readiness](http://127.0.0.1:8000/ready) and
set the connection for Flask.

```sh
curl --fail http://127.0.0.1:8000/ready
export GRAPH_SERVICE_URL=http://127.0.0.1:8000
export GRAPH_SERVICE_TOKEN_FILE="$PWD/.graph-service-token"
```

```powershell
Invoke-RestMethod http://127.0.0.1:8000/ready
$env:GRAPH_SERVICE_URL = 'http://127.0.0.1:8000'
$env:GRAPH_SERVICE_TOKEN_FILE = Join-Path $PWD '.graph-service-token'
```

Existing values in the app’s `.env` take precedence over shell values. Check
any existing `GRAPH_SERVICE_URL` and token settings before launching. Choose
either `GRAPH_SERVICE_TOKEN_FILE` or `GRAPH_SERVICE_TOKEN` for Flask. If
using a different Graphiti port, pass `--port` to the service and use the
matching URL for Flask.

```sh
uv sync --project backend --python 3.11 --locked
npm ci
npm ci --prefix frontend
npm run dev
```

Graphiti binds to IPv4 loopback by default. Run one service process per
database. Readiness checks connectivity and index initialization without
calling model endpoints. If services fail to start, check
`docker compose ps -a` and `docker compose logs --tail 100 neo4j graph-service`,
or read the native terminal output. Verify matching tokens, the Neo4j
password and the correct host or Compose address before retrying. For model
errors, check the relevant URL, key, model and embedding dimension.

## Project behavior

Start a project by uploading files or pasting text on the home page. Enter the
objective separately in **Simulation Requirement**. On reopening a text
project, expand **Pasted source context** in the ontology step.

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
Projects with legacy Zep graph references open the recovery page. Use it to
read saved reports and stage a separate local project from retained source.

The inspector uses `GET /api/graph/data/{graph_id}`. Reset through
`POST /api/graph/project/{project_id}/reset` to retain the source and
ontology. Send `DELETE /api/graph/delete/{graph_id}` to delete just the graph
or `DELETE /api/graph/project/{project_id}` to delete the project and graph.
The delete routes return 404 for an already removed reference. Active builds,
readers, reports and simulations can block conflicting operations with 409.
Run one Flask process for lifecycle coordination, which uses in-process locks.

## Simulation memory

The **Save simulation activity to the project graph** setting sits beside the
round controls and starts checked. With updates on, reports can retrieve newly
recorded graph evidence once the writes settle. With updates off, the graph
retains source facts and any activity from earlier runs. It has no new activity
from this run. The simulation still records actions in its run logs, and the
report agent can interview participants while their environment is available.

For API clients, send `enable_graph_memory_update: true` to
`POST /api/simulation/start` to write successful OASIS actions to the project's
graph. The API defaults to `false` when the field is omitted. Activity uses the logged UTC timestamp and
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
The servers bind to loopback. The fixture uses deterministic model responses, synthetic simulation actions,
and actual Graphiti reads and writes against Neo4j. It calls no external model APIs.

```sh
uv run --project graph-service --locked python scripts/graph-local-fixture.py service --state .graph-fixture --port 18000 --bolt-uri bolt://127.0.0.1:17687
uv run --project backend --locked python scripts/graph-local-fixture.py backend --state .graph-fixture --port 15001 --service-port 18000 --synthetic-simulation
VITE_API_BASE_URL=http://127.0.0.1:15001 npm run dev --prefix frontend -- --host 127.0.0.1 --port 13000 --strictPort --no-open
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
5. Open environment setup for each project. Run a simulation with **Save simulation activity to the project graph** checked on one project and unchecked on the other. Optionally set a custom round limit. The run log reports whether graph writes are enabled. Generate a report for both runs after they finish. The unchecked run still generates a report from its project graph without appending activity from that run.
6. Use the graph delete or project reset endpoint against one project and
   reopen the other. Its graph remains available.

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
