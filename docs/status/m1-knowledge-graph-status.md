# Milestone status — M1 — Knowledge graph: build and explore projects with Graphiti and Neo4j

- **Date:** 2026-12-04 (America/Sao_Paulo)
- **Snapshot base SHA:** `e875291874dab653d315e8e2c24cced0913535d7`
- **Milestone:** Knowledge graph: build and explore projects with Graphiti and Neo4j (#1)
- **Outcome epic:** #4 — still open; no issue state was changed by this snapshot
- **Author role:** documenter

## Outcome

Civilization now provides an opt-in, local Graphiti and Neo4j path for building, inspecting, searching, reopening, resetting, and deleting isolated project graphs without a Zep credential. It preserves the existing graph inspector response and keeps the current Zep-backed simulation workflow available for legacy cloud projects.

The milestone’s defined graph build and lifecycle were exercised end to end with two independent projects, deterministic model responses, disposable Neo4j, and no observed Zep calls. All seven child issues (#8–#14) are closed. The parent epic #4 remains open in GitHub.

## Issue / PR table

| Issue | Title | State | Merged PR | Notes |
|-------|-------|-------|-----------|-------|
| [#8](https://github.com/marcelusfernandes/civilization/issues/8) | Capture graph and project contracts | Closed | [#22](https://github.com/marcelusfernandes/civilization/pull/22) | Offline contract fixtures and assertions; QA passed 165 tests. |
| [#9](https://github.com/marcelusfernandes/civilization/issues/9) | Verify Graphiti compatibility | Closed | — | Investigation informed the isolated runtime and compatibility probe recorded in [#23](https://github.com/marcelusfernandes/civilization/pull/23). |
| [#10](https://github.com/marcelusfernandes/civilization/issues/10) | Provision persistent Neo4j | Closed | [#23](https://github.com/marcelusfernandes/civilization/pull/23) | Optional local and Docker setup with persistent storage. |
| [#11](https://github.com/marcelusfernandes/civilization/issues/11) | Configure Graphiti runtime and project-scoped interface | Closed | [#28](https://github.com/marcelusfernandes/civilization/pull/28) | Separate locked private service; QA passed 169 backend/repository tests and 10 graph-service tests. |
| [#12](https://github.com/marcelusfernandes/civilization/issues/12) | Ingest typed Graphiti document chunks | Closed | [#40](https://github.com/marcelusfernandes/civilization/pull/40) | Durable, retryable typed ingestion with provenance. |
| [#13](https://github.com/marcelusfernandes/civilization/issues/13) | Read, search, and delete isolated project graphs | Closed | [#39](https://github.com/marcelusfernandes/civilization/pull/39) | Project-scoped graph operations and safe deletion. |
| [#14](https://github.com/marcelusfernandes/civilization/issues/14) | Expose local graph builds and safe lifecycle operations | Closed | [#41](https://github.com/marcelusfernandes/civilization/pull/41) | End-to-end local graph workflow and UI integration. |

## Decisions this milestone

| Kind | Path | Summary |
|------|------|---------|
| ADR | [docs/decisions/adr/0001-graphiti-runtime.md](../decisions/adr/0001-graphiti-runtime.md) | Accepted by Marcelus Fernandes on 2026-12-04: option 1, run Graphiti as a private service with a separate dependency lock. Preserve OASIS dependencies and keep the graph database private. |

## Follow-ups

No outstanding review or QA findings were reported by the merged milestone PRs. Simulation and report support for local Graphiti projects remain outside this milestone and are explicitly pending provider migration. Existing cloud references continue through the legacy Zep path; this milestone does not migrate saved cloud projects or enable mixed-provider simulation.

## QA / dogfood result

**PASS** at [PR #41](https://github.com/marcelusfernandes/civilization/pull/41), tested at `ccc0d42d279f35f2ccd3bf14d32ad82c7e2fc89f`.

- In headless Chrome, QA uploaded the North and South fixtures into separate projects. Each SVG showed two entities and a COLLABORATES_WITH relationship, their UUIDs were disjoint, and reopening North preserved its UUIDs. The GraphRAG copy described the graph service and Build Complete was marked completed. Zero Zep calls were observed.
- The backend and repository workflow passed 181 tests against disposable Neo4j with deterministic models, including controlled failures, concurrency, interruption recovery, reload after restart, cardinality checks, and isolated deletion.
- All 19 Graphiti service tests passed against real Neo4j. Two dependency deprecation warnings were emitted.
- This validates the local graph path only. Live provider quality and simulation/report cutover remain outside this milestone.

## Notes

The graph-only setup is documented in the [README](../../README.md) and [private Graphiti runtime guide](../graph/private-runtime.md). The README already reflects the delivered graph workflow and its simulation/report limitation. The [decision index](../decisions/README.md) lists ADR 0001 and has no missing ADRs or notes.
