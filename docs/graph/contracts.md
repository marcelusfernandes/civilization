# Graph and project contracts

These examples record Civilization's current behavior. The synthetic data in
[graph_contracts.json](../../backend/tests/fixtures/graph_contracts.json)
uses application field names and can serve as input and expected output for
another graph implementation. The current tests adapt the fixture to the
Zep SDK boundary through in-memory fakes.

## Consumer operations

| Consumer | Operations | Data and behavior to preserve |
| --- | --- | --- |
| Project upload and graph build | Read the saved ontology and extracted text. Split text with the project's chunk size and overlap. Create the project graph, apply the ontology and ingest the ordered chunks. Track the task until ingestion and graph reads complete. | Keep project, graph and task identifiers distinct. Apply custom entity and relationship types, their attributes and directed source/target type pairs. Persist enough build state to identify the graph and recover from interruption. |
| Graph inspector | Read all node and edge pages for the selected graph and return them through GET /api/graph/data/{graph_id}. | Return graph_id, nodes, edges, node_count and edge_count within the success envelope. Nodes carry uuid, name, labels, summary, attributes and created_at. Edges carry uuid, name, fact, fact_type, source and target UUIDs and names, attributes, creation and validity timestamps, and episode references. Resolve endpoint names across pages. An existing empty graph has empty arrays and zero counts. |
| Simulation preparation and profile generation | Filter nodes by ontology labels and optionally load their neighboring nodes and incident edges. Search the current graph for supplemental facts about a profile. | Ignore generic Entity and Node labels for type selection. An explicit type list limits the results. Expose UUID, name, labels, summary and attributes to profile generation. Retain incoming and outgoing direction plus the other endpoint's UUID. A generic node may still appear as a neighbor. |
| Report evidence | Search nodes or edges by graph and query, enumerate graph data, retrieve node details and find incident edges in either direction. | Preserve node summaries and fact text, edge UUIDs, directed endpoints and temporal evidence. Listing edges leaves endpoint names unset until enrichment. Reports distinguish business validity (valid_at and invalid_at) from record creation (created_at) and expiration (expired_at). Each may be null when unknown. |
| Project management | Load and save project metadata, reuse active or completed builds, and reset or delete a project's graph. | Keep ownership scoped to graph_id. A prior project file loads even when the cloud checkpoint fields are absent. The current API reports a stale build without a recoverable checkpoint as HTTP 409 with recoverable=true and saves the failed project with its graph reference. Reset and delete remove the graph before discarding its project reference and reject changes while graph consumers are active. |

Graph-scoped reads follow pagination to completion. A short page can still have
a continuation, so consumer counts and endpoint lookups need rows from later
pages. Repeated continuation tokens fail instead of looping. Identifiers are
opaque. Similar text and entity names in separate projects do not imply shared
nodes, relationships or ingestion state.

## Zep Cloud adapter fields

- Project zep_batch_id stores a Zep batch handle. Project
  zep_batch_operation_id stores Civilization's reconciliation digest over the
  graph ID and ordered chunks for that batch. Earlier project files default
  both fields to null. An alternative storage implementation can keep its
  own checkpoint representation while preserving project and task behavior.
- Batch statuses, item sequence indices, episode UUIDs from the batch SDK,
  and the Zep-Next-Cursor response header belong to the current integration.
  A new provider can use its own continuation and completion mechanisms.
- The SDK reads object identifiers through uuid_ and can supply provenance
  as episodes or episode_ids. The public graph response uses uuid and
  exposes episodes as a list of opaque source references. Facts, directed
  endpoints, temporal fields and provenance are consumer data. Preserve
  those meanings when mapping provider-specific identifiers and field names.
- The SDK's ontology model classes and search reranker are implementation
  details. The saved ontology definition and the application-facing search
  results are the inputs and outputs consumers depend on.

## Running the examples

Run the following from the repository root with the backend's locked
dependencies. The fixture tests need no live graph service or model key.
The Flask graph routes receive a synthetic value for their legacy API-key
guard, and every provider call goes to a local fake.

```sh
uv run --project backend --locked python -m pytest backend/tests/test_graph_contracts.py -q
uv run --project backend --locked python -m pytest backend/tests tests -q
```

The fixture covers two projects with similar text, an empty graph, a prior
project file and an interrupted build with no resumable checkpoint. The
existing lifecycle, paging and retry suites additionally cover a resumable
batch, the graph-in-use guard, opaque cursors and ambiguous write recovery.
The [private runtime walkthrough](private-runtime.md#synthetic-walkthrough) exercises the same public graph response with Graphiti and Neo4j.
