# English workflow regression checks

The browser walkthrough runs separate checks for locale migration and for the complete workflow. The navigation matrix opens a fresh browser context for each initial preference (absent, English, `zh`, `zh-CN`, or unsupported). It preloads storage once and verifies the stored locale, HTML language, outgoing API header, English form validation, and English legacy-list failure on first load and reload. The legacy-list failure is a synthetic HTTP 503.

The same walkthrough then exercises graph memory off and on with separate fresh contexts, deterministic providers, and disposable Neo4j. The browser run covers scenario failure and retry, upload, graph failure and build resume, preparation, simulation, report, and follow-up interaction. The [CI workflow](../../.github/workflows/relentless-ci.yml) shows how to provision the disposable services and run all six integration scenarios.

The backend diagnostics suite sends no language header, `zh`, and `zh-CN` through the full Flask app and checks English progress and errors. Generator prompt captures check English instructions alongside the original multilingual input. Saved report tests preserve Markdown and chat history, and receipt replay validates historical digests while checking that new activity uses English templates.

## Tracked source audit

`tests/test_english_source_audit.py` checks tracked UTF-8 files from `git ls-files -z`, including comments, docstrings, docs, setup, examples, test expectations, and public SVG assets. It flags literal Han ideographs, including shared characters used in multilingual fixtures. It also checks tracked path names. The audit operates on the Git checkout. Uploads, provider responses, generated artifacts, and local runtime data remain outside its scope.

The [exception manifest](../../tests/fixtures/english_source_audit.json) records each reviewed exception. For a text file it pins the count and SHA-256 of the sorted matching lines, including duplicates. The exact line fingerprints keep new text from inheriting an existing exception. The remaining matches are compatibility readers, historical receipt reconstruction, and tests of multilingual input or archived data. Milestone status snapshots describe the behavior at the time they were written. The license and third-party notices stay verbatim and currently require no exception.

The PNG screenshot was visually reviewed for English copy. The manifest pins its bytes so a changed binary requires review. Inspect the visible text in a new or changed binary asset before updating its entry.
