# Milestone 6 — English throughout Civilization

Civilization now uses English for its interface, API responses, diagnostics, simulation runtime, prompts, graph activity, reports, guides, and bundled screenshot. The browser no longer offers a locale selector. Previously saved locale preferences migrate to English while project content and historical records remain readable.

## Delivery

This snapshot covers [milestone #6](https://github.com/marcelusfernandes/civilization/milestone/6) at [main commit 5363490](https://github.com/marcelusfernandes/civilization/commit/53634906d70582f63210cdd40e9d72cdc99eb7a0) on 2026-12-04 (America/Sao_Paulo). All nine child issues are closed and their merged changes are included in that commit. The nine changes belong to [epic #59](https://github.com/marcelusfernandes/civilization/issues/59).

| Issue | Merged PR | Shipped area |
| --- | --- | --- |
| [#60](https://github.com/marcelusfernandes/civilization/issues/60) | [#69](https://github.com/marcelusfernandes/civilization/pull/69) | English defaults for the browser and API, with the locale selector and Chinese catalog removed. |
| [#61](https://github.com/marcelusfernandes/civilization/issues/61) | [#76](https://github.com/marcelusfernandes/civilization/pull/76) | English workflow copy and support for saved preparation labels. |
| [#62](https://github.com/marcelusfernandes/civilization/issues/62) | [#75](https://github.com/marcelusfernandes/civilization/pull/75) | English API responses, diagnostics, and interview guidance. |
| [#63](https://github.com/marcelusfernandes/civilization/issues/63) | [#72](https://github.com/marcelusfernandes/civilization/pull/72) | English ontology, profile, and simulation configuration prompts. |
| [#64](https://github.com/marcelusfernandes/civilization/issues/64) | [#73](https://github.com/marcelusfernandes/civilization/pull/73) | English simulation runtime, IPC messages, and OASIS CLI. |
| [#65](https://github.com/marcelusfernandes/civilization/issues/65) | [#74](https://github.com/marcelusfernandes/civilization/pull/74) | English descriptions for new graph activity with historical receipt recovery. |
| [#66](https://github.com/marcelusfernandes/civilization/issues/66) | [#71](https://github.com/marcelusfernandes/civilization/pull/71) | English reports and tools while preserving archived evidence. |
| [#67](https://github.com/marcelusfernandes/civilization/issues/67) | [#70](https://github.com/marcelusfernandes/civilization/pull/70) | Consolidated English guides and refreshed English screenshot. |
| [#68](https://github.com/marcelusfernandes/civilization/issues/68) | [#77](https://github.com/marcelusfernandes/civilization/pull/77) | End-to-end English regression checks and tracked-source audit. |

## Verification

[CI run 47468836661](https://github.com/marcelusfernandes/civilization/actions/runs/47468836661) succeeded. Its checks job ran backend and repository tests, frontend tests and build, then the local source-to-report workflow. The graph-service job ran its tests and built the service image. The workflow required all six disposable Neo4j integration scenarios. It preserved the `civilization-graph-workflow` artifact with JUnit results and screenshots.

The [QA result on PR #77](https://github.com/marcelusfernandes/civilization/pull/77#issuecomment-7430465745) records independent focused checks and the integrated results. The team verified 242 backend and repository tests, 20 graph-service tests, 22 frontend tests, a production build, and all six disposable Neo4j scenarios. Chromium covered fresh, English, old `zh` and `zh-CN`, and unsupported saved preferences on first navigation and reload. It also completed scenario retry and project reopen, upload, graph failure and resume, preparation, simulation, report, and follow-up chat with graph memory off and on. API diagnostics, prompts, Unicode report storage, and historical receipt replay were checked.

These checks use synthetic or deterministic provider responses, fixtures, and disposable services. They do not measure live model quality or validate real project data. The run reported a bundle-size advisory and existing npm dependency audit findings.

## Compatibility and audit scope

Old `zh` and `zh-CN` preferences now resolve to English. Existing multilingual source, names, identifiers, quotations, Unicode reports, archived tool output, and historical Graphiti receipts remain preserved. New graph activity is described in English. Receipt recovery retains a frozen formatter to verify historical digests.

The tracked-source audit rejects unreviewed Han ideographs in tracked UTF-8 content and asset paths. Its fingerprinted exceptions cover compatibility readers, historical receipt reconstruction, and multilingual input or archived-data tests. Uploads, provider responses, generated artifacts, and local runtime data are outside the audit. The license and third-party notices remain verbatim.

## Decision and follow-ups

[ADR 0001](../decisions/adr/0001-graphiti-runtime.md) remains accepted and governs the private Graphiti service with its separate dependency lock. No new ADR was introduced. PR #77 reported no unresolved review or QA follow-ups at this snapshot.
