# ADR 0001 — Isolate Graphiti dependencies from the simulation runtime

- **Status:** proposed
- **Date:** 2026-12-04 (America/Sao_Paulo)
- **Issue:** #11
- **Human gate:** required
- **Decided by:** pending

## Context

Civilization must keep the OASIS simulation working while replacing Zep Cloud. In #9, the current OASIS pin required the Neo4j Python driver at 5.23.0. Graphiti 0.32.1 required at least 5.26.0. The older Graphiti 0.11.6 resolved alongside OASIS but lacked the typed edge arguments needed by the project ontology.

The investigation ran Graphiti with its own Python dependencies on a real Neo4j database. The unresolved choice is how the Flask backend should reach this isolated runtime. Both options preserve the current model access and the public Civilization API.

## Options

### 1. Private Graphiti service with a separate lock

Run a small internal service beside the application and Neo4j. Use a private Compose network and a loopback endpoint for native development. Keep the graph database private. Expose only project-scoped operations through the internal interface.

This gives one place to own the asynchronous client, connection pooling and index initialization. It adds a process to launch and monitor, an internal protocol and explicit timeout, access and readiness controls. Changing the transport later would require replacing the service adapter and deployment wiring.

### 2. Local worker process with a separate lock

Launch an isolated Graphiti worker from the backend and communicate over standard input and output. This avoids a new network listener and keeps deployment inside the application container.

The backend must manage process restarts, request correlation, cancellation, concurrent Flask callers and index initialization across workers. Changing transports later requires replacing the process supervisor and adapter. The domain interface and database can stay unchanged.

## Decision

Pending the maintainer's choice. Option 1 is recommended for the current mix of Flask requests, long-running simulation writes and report queries.

## Consequences

Both options require a separate dependency lock, isolated project identifiers, bounded failures, explicit cleanup and one owner for schema setup. Test repeated and overlapping startup against real Neo4j. Keep real model credentials out of CI. Loading Graphiti into the OASIS environment with overridden pins is unsupported by the compatibility evidence.

## Evidence

- [Compatibility investigation #9](https://github.com/marcelusfernandes/civilization/issues/9)
- [Runtime requirements #11](https://github.com/marcelusfernandes/civilization/issues/11)
- [Graphiti quick start](https://help.getzep.com/graphiti/getting-started/quick-start)
