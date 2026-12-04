"""Project-scoped operations supplied by the ingestion adapter."""

from .protocol import Operation

OPERATIONS: dict[str, Operation] = {}
