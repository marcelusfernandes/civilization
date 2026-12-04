from collections.abc import Awaitable, Callable
from typing import Any

from .runtime import ProjectGraph

Operation = Callable[[ProjectGraph, dict[str, Any]], Awaitable[dict[str, Any]]]


class OperationError(Exception):
    """A safe application error returned to the internal caller."""

    def __init__(self, status: int, code: str):
        super().__init__(code)
        self.status = status
        self.code = code
