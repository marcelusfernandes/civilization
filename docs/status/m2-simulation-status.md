# Milestone status — M2 — Simulation: complete the full workflow without Zep Cloud

- **Date:** 2026-12-04 (America/Sao_Paulo)
- **Snapshot base SHA:** `67b76ad87e0d0b0557262b98ffecc53573418dd9`
- **Milestone:** Simulation: complete the full workflow without Zep Cloud (#2)
- **Outcome epic:** #5 — still open; this snapshot does not change issue state
- **Author role:** documenter

## Outcome

Civilization now prepares simulation agents from the project graph, writes successful OASIS activity to Graphiti, waits for graph writes before reporting, and grounds reports and follow-up answers in project-scoped evidence. Existing projects have an explicit, reversible recovery path, and the application no longer requires the Zep SDK or a Zep key. The full user workflow was exercised in English and Chinese with graph-memory updates both disabled and enabled.

All seven child issues (#15–#21) are closed and their PRs are merged. The outcome epic #5 remains open in GitHub.

## Issue / PR table

| Issue | Title | State | Merged PR | Notes |
|-------|-------|-------|-----------|-------|
| [#15](https://github.com/marcelusfernandes/civilization/issues/15) | Prepare simulation agents from Graphiti entities and context | Closed | [#43](https://github.com/marcelusfernandes/civilization/pull/43) | Project-scoped entity and profile preparation. |
| [#16](https://github.com/marcelusfernandes/civilization/issues/16) | Persist simulation activity and wait for graph writes before reporting | Closed | [#45](https://github.com/marcelusfernandes/civilization/pull/45) | Activity writes drain before report admission; failures remain recoverable. |
| [#17](https://github.com/marcelusfernandes/civilization/issues/17) | Ground report tools and follow-up answers in Graphiti facts | Closed | [#46](https://github.com/marcelusfernandes/civilization/pull/46) | Scoped retrieval with current and historical evidence. |
| [#18](https://github.com/marcelusfernandes/civilization/issues/18) | Open legacy projects safely and offer a recoverable graph transition | Closed | [#44](https://github.com/marcelusfernandes/civilization/pull/44) | Recovery works on an isolated copy and preserves the original project. |
| [#19](https://github.com/marcelusfernandes/civilization/issues/19) | Remove the Zep SDK and cloud key from runtime and installation | Closed | [#47](https://github.com/marcelusfernandes/civilization/pull/47) | Graphiti is the active graph runtime; documented legacy references remain. |
| [#20](https://github.com/marcelusfernandes/civilization/issues/20) | Align graph setup, UI messages and recovery instructions with Neo4j | Closed | [#48](https://github.com/marcelusfernandes/civilization/pull/48) | English and Chinese setup and simulation controls updated. |
| [#21](https://github.com/marcelusfernandes/civilization/issues/21) | Verify the complete document-to-report workflow without Zep | Closed | [#53](https://github.com/marcelusfernandes/civilization/pull/53) | CI requires five workflow scenarios; QA completed the browser walkthrough in both languages. |
| [#5](https://github.com/marcelusfernandes/civilization/issues/5) | Move simulation memory and report retrieval to the project graph | Open | — | Outcome epic; no issue state was changed by this snapshot. |

## Decisions this milestone

| Kind | Path | Summary |
|------|------|---------|
| ADR | [docs/decisions/adr/0001-graphiti-runtime.md](../decisions/adr/0001-graphiti-runtime.md) | Accepted by Marcelus Fernandes on 2026-12-04: run Graphiti in a private service with a separate dependency lock; keep OASIS dependencies intact and the graph database private. |

## Follow-ups

The minor review follow-up associated with PR #53 is to extend the multiline fixture comparator regression so it checks a fact containing a Markdown subheading before its citation. This remains a follow-up item; no new issue was opened in this documentation task.

## QA / dogfood result

**PASS** at [PR #53](https://github.com/marcelusfernandes/civilization/pull/53), tested at `4896de32fbdd8deacd518ac894cfc4a954954423`.

### Required workflow scenarios

All five opt-in scenarios passed with zero skips, errors, or failures in 237.77 seconds against disposable Neo4j 5.26.34 and the real, separately locked Graphiti service. CI makes all five scenarios mandatory; omitting the Neo4j prerequisites with `GRAPH_WORKFLOW_REQUIRED=1` fails fixture setup. Coverage includes project isolation, restart, legacy recovery, delayed writes, failed writes and retry, stop, and safe cleanup.

### OASIS execution and activity persistence

The installed OASIS parallel runner executed a dedicated one-round run on both platforms. Configured deterministic posts were matched across SQLite traces, UTC action logs, and durable Graphiti episodes. The run also verified the close-environment IPC acknowledgement and stopped environment. This dedicated run exercised the installed OASIS engines. The separate browser and synthetic workflow paths use a controlled activity emitter for their simulated posts and failure cases; those paths do not claim another installed-engine run.

### Browser walkthrough

Chromium completed upload, graph build retry and reload, graph visualization, agent preparation, report replay, and a report-agent follow-up in English and Chinese. With graph memory off, the run added zero activity episodes. With memory on, it added two and kept reporting blocked until the final write settled. Eight captures were generated, including both completed follow-up screens.

### Backend, Graphiti service, frontend, and CI checks

- The regular backend and repository suite passed **173 tests**. Its five opt-in workflow cases are skipped in the default run and were required and passed separately above.
- The Graphiti service suite passed **20 tests** against real Neo4j.
- The frontend suite passed **7 tests**; `npm run build` succeeded with existing Vite chunk-size and mixed-import warnings.
- GitHub Actions passed both `checks` and `graph-service` jobs on the PR head SHA. JUnit results and browser captures were retained as the `civilization-graph-workflow` artifact.

### Limits and recovery scope

This credential-free evidence does not establish live model quality. Generation, token counting, embeddings, and the browser activity feed used deterministic fixtures; the workflow did not call live model providers or make a live-provider quality claim. The OASIS engines ran, but the configured posts and failure inputs were controlled test data.

Legacy recovery preserves the original project and its saved report artifacts and can rebuild an isolated local graph from retained source material. It does not restore the old cloud graph or prove that historical activity can be reconstructed. If source material is unavailable, past graph evidence is unavailable; the project is not silently or destructively converted.

## Notes

At the milestone close, the [English README](../../README.md) and the now-retired [Chinese README](https://github.com/marcelusfernandes/civilization/blob/c13e8d0ea98efbfcec04c5ba45bdc8492d2a9fa6/README-ZH.md) described the delivered local Graphiti workflow and model-dependent simulation behavior. The decision index at [docs/decisions/README.md](../decisions/README.md) lists ADR 0001; no index or README changes were needed.
