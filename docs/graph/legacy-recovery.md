# Recover a legacy Zep project

Open **Legacy projects** on the home page and choose the original project. This
list includes projects without a saved simulation and projects that retain a
Zep batch checkpoint. An old project bookmark opens the same recovery page.

The page checks retained files on the application host. It distinguishes
extracted text from retained uploads. Recovery can extract the supported
uploads again if the extracted text is missing. It reuses the saved ontology
when available. If the ontology is missing and the original simulation request
was saved, it generates a new ontology using the configured model. When the page
finds readable report text associated with a saved simulation, select the report
to read it directly from disk. The home page history and saved report bookmarks
also open completed reports with retained Markdown when replay logs are missing.

For service startup and database restore, see the [private runtime guide](private-runtime.md) and [Neo4j backup instructions](local-neo4j.md#backup-and-restore). Read the [Chinese recovery notes](setup-zh.md#旧项目恢复).

## Create and recover a copy

1. Open **Create local copy** and review the confirmation. **Cancel** returns
   to the recovery page without making changes.
2. Confirm to stage a separate Graphiti project. The application saves
   **legacy-backup.zip** in the new project directory. The archive contains the
   original project JSON, extracted text when present and regular files retained
   under the original project's **files/** directory. The backup omits remote
   graphs and artifacts stored in the separate simulation and report directories.
3. The copy opens in the graph builder. It gets its own project ID, graph ID and
   build task. If preparation fails, the application discards the staged files
   and the original remains available. Retry **Create local copy**. If graph
   ingestion fails after the copy opens, use **Retry graph build** to resume
   the copy. You can also return to the recovery page and reopen the copy.
4. To roll back, return to the original project's recovery page and confirm
   **Discard local copy**. This deletes only the copy, its backup and its local
   graph. An active build or unavailable graph service can delay the discard.
   Retry once the operation can finish. Keep the archive separately before
   discarding if you need it for safekeeping.

A reconstructed graph reflects the available documents and the ontology used
for that build. It cannot continue a Zep batch or recreate the earlier
graph, later simulation writes, search state or missing source. The original
project metadata, source, saved runs and reports remain in place. Recovery
never sends its Zep identifiers to the private graph service or contacts
Zep Cloud. Graph extraction and ontology generation use the configured
model endpoints, as they do for a new project.

## Verify with synthetic data

The project-recovery tests cover legacy metadata with and without inputs,
saved report access, a stale Zep batch, cancellation, failed staging, repeat
submission and rollback. The private runtime integration fixture also builds
a copy against Neo4j, injects an ingestion failure, restarts the processes,
retries and discards the new graph. It checks the original artifacts byte for byte. Its backend runs in the locked application environment without a cloud SDK. Follow the
[synthetic runtime setup](private-runtime.md#synthetic-walkthrough) to run it.

    uv run --project backend --locked python -m pytest backend/tests/test_legacy_recovery.py -q
    uv run --project backend --locked python -m pytest tests/test_local_graph_workflow.py -k legacy_copy -q
