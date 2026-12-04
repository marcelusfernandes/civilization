# Graph and project contracts

These examples record Civilization's current behavior. The synthetic data in
[graph_contracts.json](../../backend/tests/fixtures/graph_contracts.json)
uses application field names. The tests pass it through the private Graphiti
service protocol using in-memory transports.

## Consumer operations

| Consumer | Operations | Data and behavior to preserve |
| --- | --- | --- |
| Project source and graph build | Read the saved ontology and source text. Split text with the project's chunk size and overlap. Create the project graph, apply the ontology and ingest the ordered chunks. Track the task until ingestion and graph reads complete. | Keep project, graph and task identifiers distinct. Apply custom entity and relationship types, their attributes and directed source/target type pairs. Persist enough build state to identify the graph and recover from interruption. |
| Graph inspector | Read all node and edge pages for the selected graph and return them through GET /api/graph/data/{graph_id}. | Return graph_id, nodes, edges, node_count and edge_count within the success envelope. Nodes carry uuid, name, labels, summary, attributes and created_at. Edges carry uuid, name, fact, fact_type, source and target UUIDs and names, attributes, creation and validity timestamps, and episode references. Resolve endpoint names across pages. An existing empty graph has empty arrays and zero counts. |
| Simulation preparation and profile generation | Filter nodes by ontology labels and optionally load their neighboring nodes and incident edges. Search the current graph for supplemental facts about a profile. | Ignore generic Entity and Node labels for type selection. An explicit type list limits the results. Expose UUID, name, labels, summary and attributes to profile generation. Retain incoming and outgoing direction plus the other endpoint's UUID. A generic node may still appear as a neighbor. |
| Report evidence | Search nodes or edges by graph and query, enumerate graph data, retrieve node details and find incident edges in either direction. | Preserve node summaries and fact text, edge UUIDs, directed endpoints and temporal evidence. Listing edges leaves endpoint names unset until enrichment. Reports distinguish business validity (valid_at and invalid_at) from record creation (created_at) and expiration (expired_at). Each may be null when unknown. |
| Project management | Load and save project metadata, reuse active or completed builds, and reset or delete a project's graph. | Keep ownership scoped to graph_id. A prior project file loads when legacy checkpoint fields are absent. After a restart, a local build can recover from its durable ingestion checkpoint. An old cloud graph requires explicit recovery and retains its original metadata. Reset and delete remove the graph before discarding its project reference and reject changes while graph consumers are active. |

Graph-scoped reads follow pagination to completion. A short page can still have
a continuation, so consumer counts and endpoint lookups need rows from later
pages. Repeated continuation tokens fail instead of looping. Identifiers are
opaque. Similar text and entity names in separate projects do not imply shared
nodes, relationships or ingestion state.

## Project source

Send `POST /api/graph/ontology/generate` as multipart form data with a nonblank
`simulation_requirement`. With `source_type=upload`, send the documents in
repeated `files` parts. Requests without `source_type` default to upload.
With `source_type=text`, send the nonblank passage in `source_text`. Only the
selected source is used. With `source_type=prompt`, send the requirement alone.
This mode makes one additional model call to generate a hypothetical scenario.
If it fails or produces empty text, the endpoint returns HTTP 502 with code
`scenario_generation_failed`, so the caller can retry with the same requirement.

The project keeps its text and requirement separately. Builds and graph retries
read the saved source. `GET /api/graph/project/{project_id}` returns `source_type`
and the saved `source_text` for pasted and generated sources, with line endings
normalized to LF. `source_type=prompt` identifies the saved text as generated
assumptions.

## Legacy project files

The recovery API recognizes saved `zep_batch_id` and
`zep_batch_operation_id` values as legacy metadata. These identifiers stay
with the original project. Rebuilding from retained source uses a scoped
Graphiti graph with its own ingestion manifest and episode identifiers.

## Running the examples

Run the following from the repository root with the backend's locked
dependencies. The fixture tests need no live graph service or model key.
Flask graph operations in these tests use local synthetic fixtures.

```sh
uv run --project backend --locked python -m pytest backend/tests/test_graph_contracts.py -q
uv run --project backend --locked python -m pytest backend/tests tests -q
```

The fixture covers two projects with similar text, an empty graph, a prior
project file and recovery from an interrupted legacy build. The lifecycle,
paging, and integration suites cover the local checkpoint, the graph-in-use
guard, opaque cursors and ambiguous write recovery.
The [private runtime walkthrough](private-runtime.md#synthetic-walkthrough) exercises the same public graph response with Graphiti and Neo4j.
