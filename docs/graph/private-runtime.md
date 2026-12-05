# Private Graphiti runtime

Civilization uses the private Graphiti runtime for new projects. The runtime
owns Graphiti 0.32.1 and Neo4j driver 5.28.4 in `graph-service/uv.lock`. The
OASIS backend keeps its separate Python environment.

Use the [legacy project recovery page](legacy-recovery.md) to inspect saved
reports and create a new local copy from retained source.

## Configure the application and private service

Use Docker Compose 2.24 or later for Neo4j. For native development also
install Node.js 22.12 or later in the 22.x series, Python 3.11 and uv. Run setup
commands from the repository root.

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

For parallel simulations, optionally configure a separate Reddit model with
`LLM_BOOST_API_KEY`, `LLM_BOOST_BASE_URL` and `LLM_BOOST_MODEL_NAME` in `.env`.
Leave all three commented out to use the main provider for both platforms.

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

Start a project with **Upload files**, **Paste text**, or **Generate a scenario**.
Enter the objective in **Simulation Requirement**. The scenario option needs only
the objective and adds a model call to create hypothetical starting conditions.
The ontology step shows the original requirement with **Pasted source context**
or **AI-generated assumptions**. Graph retries read the saved text. If scenario
generation fails, you can retry or edit the same requirement.

The app saves the graph ID and provider before ingesting the first chunk. Reopen
the project to track an active build or continue a build interrupted by an
application restart.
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

Each simulation has a bounded queue. The worker makes up to three attempts per
activity. During finalization, each acknowledgement renews a two-minute idle
window. A queue that keeps making progress may take longer than two minutes.
The separate graph service request timeouts still apply.

Step 3 and both run-status endpoints show `graph_sync` with `committed`, `total`,
`pending` and `can_resume`. Counts include successful actions except `DO_NOTHING`.
While recovery checks receipts, `committed` and `pending` are null. The graph
shows a processing notice only when `writing` is true and `pending` is positive.
A stopped writer can leave a backlog even while the simulation is running.
If synchronization fails after the rounds finish, keep the original logs and
graph. Wait for outstanding writes to settle, then choose **Resume Graphiti sync**
or send `POST /api/simulation/<simulation_id>/resume-graph-sync` without a body.
The endpoint returns HTTP 202. Poll run-status until `completed` or `failed`.
Reloading the page does not start another simulation.

Recovery uses the original run identifier and byte offsets, checks the saved
episode IDs and digests, and submits only missing actions. Processing missing
actions can incur model charges. Older runs require a single unambiguous run
identifier in Graphiti and complete logs for that run. Inconsistent logs,
conflicting receipts and changed graphs block recovery. A failed run retains
`graph_memory_incomplete: true` and reporting remains blocked until verification
succeeds. A recovered run does not reopen the interview environment.

Keep the original platform action logs, including their byte offsets, timestamps,
names and action arguments. Keep the simulation's saved checkpoint and existing
graph receipts. Recovery can reproduce the exact pre-English activity wording
and punctuation to verify an existing receipt. Verified receipts and graph
episodes remain intact. New episodes use English descriptions, including missing
actions recovered into a run with historical receipts. Names, quoted content and
other activity data come from the original logs.

## Synthetic walkthrough

Use a disposable checkout with no `.env`, `backend/.env` or
`.graph-service.env`. The check starts Flask, the isolated Graphiti runtime and
Vite on independently assigned loopback ports. The application data and
captures go under a temporary directory. Install the locked dependencies first.

```sh
npm ci
npm ci --prefix frontend
uv sync --project backend --python 3.11 --locked
uv sync --project graph-service --python 3.11 --locked
```

Create a fresh Neo4j 5.26.34 container with a temporary fixture password and
a randomly assigned loopback port. Run the following in Bash and keep the
terminal open until the tests finish.

```sh
proof=$(mktemp -d)
printf '%s' synthetic-workflow-password > "$proof/neo4j-password"
neo4j=$(docker run --detach --rm -p 127.0.0.1::7687 \
  -e NEO4J_AUTH=neo4j/synthetic-workflow-password neo4j:5.26.34)
trap 'docker stop "$neo4j" >/dev/null' EXIT
export GRAPH_WORKFLOW_NEO4J_URI="bolt://$(docker port "$neo4j" 7687/tcp)"
export GRAPH_WORKFLOW_NEO4J_PASSWORD_FILE="$proof/neo4j-password"
export GRAPH_WORKFLOW_SERVICE_PYTHON="$PWD/graph-service/.venv/bin/python"
npm install --prefix "$proof" --no-save --no-audit --no-fund playwright@1.58.2
export NODE_PATH="$proof/node_modules"
"$proof/node_modules/.bin/playwright" install chromium
export CIV_UI_SCREENSHOTS="$proof/screenshots"
export GRAPH_WORKFLOW_REQUIRED=1
# Wait until this Neo4j readiness probe returns 1 before running pytest.
docker exec "$neo4j" cypher-shell -u neo4j -p synthetic-workflow-password 'RETURN 1'
uv run --project backend --locked python -m pytest tests/test_local_graph_workflow.py -q -s
```

For a local Chrome or Chromium install, set `CIV_UI_CHROME` to the executable
path and omit the browser download. PowerShell uses the same commands with
these assignments and executable paths.

```powershell
$proof = Join-Path $env:TEMP ("civilization-graph-" + [guid]::NewGuid())
New-Item -ItemType Directory -Path $proof | Out-Null
$env:GRAPH_WORKFLOW_NEO4J_PASSWORD_FILE = Join-Path $proof 'neo4j-password'
Set-Content -LiteralPath $env:GRAPH_WORKFLOW_NEO4J_PASSWORD_FILE -Value 'synthetic-workflow-password' -NoNewline
$neo4j = docker run --detach --rm -p 127.0.0.1::7687 -e NEO4J_AUTH=neo4j/synthetic-workflow-password neo4j:5.26.34
$env:GRAPH_WORKFLOW_NEO4J_URI = "bolt://$(docker port $neo4j 7687/tcp)"
$env:GRAPH_WORKFLOW_SERVICE_PYTHON = (Resolve-Path 'graph-service/.venv/Scripts/python.exe').Path
npm install --prefix $proof --no-save --no-audit --no-fund playwright@1.58.2
$env:NODE_PATH = Join-Path $proof 'node_modules'
& (Join-Path $env:NODE_PATH '.bin/playwright.cmd') install chromium
$env:CIV_UI_SCREENSHOTS = Join-Path $proof 'screenshots'
$env:GRAPH_WORKFLOW_REQUIRED = '1'
# Wait until this Neo4j readiness probe returns 1 before running pytest.
docker exec $neo4j cypher-shell -u neo4j -p synthetic-workflow-password 'RETURN 1'
uv run --project backend --locked python -m pytest tests/test_local_graph_workflow.py -q -s
docker stop $neo4j
```

The browser retries a failed scenario generation,
reopens the project, and verifies that the saved assumptions and objective are
still visible. It also uploads the North and South fixture documents, builds each graph
and renders two entities and their relationship. It retries a failed ingestion,
reloads while a write is paused, opens an agent profile, picks a round limit and
runs both simulated platforms. One run has memory disabled and adds zero
activity episodes. The other run has memory enabled and adds two. While
a final write is paused, the report button stays disabled. Both runs complete a
report, compare Quick Search, Panorama Search and Insight Forge against the
original tool output, and ask “Which partnership took shape?” through the
report-agent chat. The answer contains the project's graph fact. The screenshots
include each evidence panel and the completed follow-up.

One API scenario runs the same objective through all three source modes to a
report. It confirms that each graph ingests its own source and that graph retry
after restart reuses the generated context without another scenario model call.
The other API scenarios cover two-project isolation, process restart from a
durable checkpoint, safe reset and deletion, legacy-copy rollback, an
unavailable search, a lost write response and a failed final activity write.
The scripted action emitter makes those failures reproducible. A separate
one-round test runs the installed OASIS package through the production
parallel entry point. Twitter and Reddit each execute a seeded post through
the real platform. The test matches the SQLite trace to the UTC action log
and its final Graphiti episode, then closes the environments through IPC.
The OASIS recommender tokenizer and embeddings are deterministic substitutes.
The seed post is a configured action and the round makes no autonomous model
calls. Ontology, profile, extraction and report responses are also fixtures.
The temporary Flask and Graphiti processes reject external socket operations
and fail the test if a connection or DNS lookup is attempted. Both
environments reject a Zep SDK and drop inherited Zep credentials.

GitHub Actions runs all six scenarios with `GRAPH_WORKFLOW_REQUIRED=1` and
fails if any scenario skips. The `civilization-graph-workflow` artifact holds
the JUnit results and screenshots. To run only the API scenarios locally, set
the three Neo4j and interpreter settings above and omit
`GRAPH_WORKFLOW_REQUIRED` and `GRAPH_WORKFLOW_BROWSER`. The regular backend
suite leaves this workflow opt-in.

## Optional walkthrough with live models

Use a separate disposable checkout and a fresh Neo4j database. Follow
[Configure the application and private service](#configure-the-application-and-private-service)
with separately authorized chat and embedding credentials for the run.
Use the regular Flask and Graphiti entry points in
[Native development](#native-development). Choose independent loopback ports
for Neo4j, Graphiti, Flask and Vite. Set `FLASK_HOST=127.0.0.1` and
`FLASK_PORT` when starting Flask, then point `VITE_API_BASE_URL` to that
address before starting Vite.

1. Upload [the North document](../../tests/fixtures/graph-collaboration-north.txt)
   and enter “Which partnership took shape?” Check that the graph inspector
   draws entities and relationships from that document.
2. Prepare the simulation, inspect an agent profile and run Twitter and Reddit
   with memory enabled. Use enough rounds for participants to post. Confirm
   the run reaches completion with graph writes settled before opening the
   report.
3. Open the report evidence and compare the structured panels with their raw
   results. Enter deep interaction and ask the report agent which partnership
   took shape. Compare the answer with facts found in the project.
4. Upload [the South document](../../tests/fixtures/graph-collaboration-south.txt)
   as a second project and repeat with memory disabled. Confirm the second
   report can still read source evidence and that the second run adds no
   activity. Close both environments and stop the disposable services.

Live model output and extracted facts vary with the configured providers.
This walkthrough exercises provider compatibility and autonomous model calls
separately from the deterministic CI scenarios.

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
