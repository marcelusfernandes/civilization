# Milestone status — M5 — Simulation inputs: start from files, pasted context or a prompt alone

- **Date:** 2026-12-04 (America/Sao_Paulo)
- **Snapshot base SHA:** `10dc136cdcfe4243e975020e450adadce0d2d872`
- **Milestone:** Simulation inputs: start from files, pasted context or a prompt alone (#5)
- **Outcome epic:** #49 — closed by this status PR
- **Author role:** documenter

## Outcome

Users can start a simulation from one objective and three distinct sources: PDF, Markdown or plain-text files; a passage pasted directly and saved separately from the objective; or the objective alone, which makes an additional model call to create a hypothetical scenario labeled **AI-generated assumptions**. Saved input is reused when reopening a project or retrying graph construction. All three modes continue through the same graph, agent preparation, simulation and report workflow.

Both child issues are closed through merged PRs. CI and automated workflow checks use deterministic or synthetic fixtures for model responses and scenario data; they make no live-model quality claim. PR #55 QA used real Graphiti and disposable Neo4j with deterministic model and recommender fixtures. A separate supplemental QA run exercised the installed OASIS runtime for one round with controlled posts.

## Issue / PR table

| Issue | Title | State | PR | Notes |
|-------|-------|-------|----|-------|
| [#49](https://github.com/marcelusfernandes/civilization/issues/49) | epic: choose how to supply context for a simulation | Closing with this status PR | — | Outcome epic; both native children are closed. |
| [#50](https://github.com/marcelusfernandes/civilization/issues/50) | feat: start a simulation from pasted context without a file | Closed | [#52](https://github.com/marcelusfernandes/civilization/pull/52) | Paste and upload modes preserve the shared objective; QA covered validation, saved context, reopening and the existing file formats in English and Chinese. |
| [#51](https://github.com/marcelusfernandes/civilization/issues/51) | feat: generate a simulation scenario from the objective alone | Closed | [#55](https://github.com/marcelusfernandes/civilization/pull/55) | Prompt-only scenario generation, persistence, retry and all three paths through reporting were verified. |

## Decisions this milestone

| Kind | Path | Summary |
|------|------|---------|
| Scope | [Epic #49](https://github.com/marcelusfernandes/civilization/issues/49) | Keep Simulation Requirement as the shared objective; distinguish user-supplied source text from hypothetical generated assumptions. |
| Existing ADR | [ADR 0001](../decisions/adr/0001-graphiti-runtime.md) | The private Graphiti service boundary remains in use. This milestone introduced no new architecture decision or ADR. |

## Follow-ups

None. The #55 reviewer question about list or null model output is covered by [`backend/app/utils/llm_client.py`](../../backend/app/utils/llm_client.py), which requires a top-level JSON object. An independent loopback HTTP-fake check rejected both outputs with HTTP 502 `scenario_generation_failed`. No review or QA findings remain open, and no follow-up issue was opened.

## Notes

The decision index already lists ADR 0001; there are no decision notes. The English and Chinese READMEs describe all three input modes, including the extra model call and the generated-assumptions label. No README or decision-index change was needed.
