# Milestone 5 — Simulation inputs

Civilization accepts one simulation objective with any of three starting points.

| Starting point | What happens |
| --- | --- |
| Upload files | PDF, Markdown and plain-text documents supply the context. Existing multipart clients can omit the source type. |
| Paste text | The project stores the passage separately from the objective. Both remain visible when the project reopens. |
| Generate a scenario | The objective alone triggers an additional model call. The project labels the resulting scenario **AI-generated assumptions** and reuses it when graph construction resumes. |

## Delivery

This snapshot covers [milestone #5](https://github.com/marcelusfernandes/civilization/milestone/5) at [10dc136](https://github.com/marcelusfernandes/civilization/commit/10dc136cdcfe4243e975020e450adadce0d2d872) on 2026-12-04 (America/Sao_Paulo). Both child issues of [epic #49](https://github.com/marcelusfernandes/civilization/issues/49) are closed.

| Issue | Merged change | Verification |
| --- | --- | --- |
| [#50](https://github.com/marcelusfernandes/civilization/issues/50) | [#52 — Upload or paste source material](https://github.com/marcelusfernandes/civilization/pull/52) | Switching modes preserved the objective and submitted only the selected source. Legacy uploads and reopening passed. |
| [#51](https://github.com/marcelusfernandes/civilization/issues/51) | [#55 — Generate a hypothetical scenario](https://github.com/marcelusfernandes/civilization/pull/55) | Empty generation preserved the objective for editing or retry. Graph recovery after restart reused the saved scenario. |

## Verification

[CI for PR #55](https://github.com/marcelusfernandes/civilization/actions/runs/47403758733) required all six integration scenarios to run. The three-mode test used the same objective in each project and verified the source recorded in Neo4j, agent preparation, a scripted round and a report with graph evidence. The browser walkthrough covered English and Chinese.

[Independent QA](https://github.com/marcelusfernandes/civilization/pull/55#issuecomment-7421386084) also ran one round per mode with the installed OASIS runtime, the private Graphiti service and disposable Neo4j. The tests used deterministic model and recommender responses. They do not measure live model quality.

## Decisions and follow-ups

[ADR 0001](../decisions/adr/0001-graphiti-runtime.md) continues to govern the private Graphiti service. At the milestone close, the English and Chinese instructions covered all three modes and the additional model call. The current instructions are in the [README](../../README.md).

The localization follow-up from PR #52 was addressed in PR #55. The [model client](../../backend/app/utils/llm_client.py) requires a top-level JSON object. A local HTTP test confirmed that both a list and `null` returned HTTP 502 with `scenario_generation_failed`. No review findings remain open.
