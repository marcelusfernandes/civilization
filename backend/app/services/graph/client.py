"""Private graph transport shared by Flask requests and background workers."""

from collections.abc import Mapping
from dataclasses import dataclass, field
import math
from pathlib import Path
import re
from typing import Any
from urllib.parse import urlsplit

import httpx


class GraphServiceError(RuntimeError):
    def __init__(self, message: str, *, status: int | None = None, code: str | None = None):
        super().__init__(message)
        self.status = status
        self.code = code


@dataclass(frozen=True)
class GraphServiceClient:
    url: str
    token: str = field(repr=False)
    timeout: float = 65

    @classmethod
    def from_config(cls, config: Mapping[str, Any]) -> "GraphServiceClient":
        url = str(config.get("GRAPH_SERVICE_URL") or "").strip()
        token = str(config.get("GRAPH_SERVICE_TOKEN") or "").strip()
        token_file = config.get("GRAPH_SERVICE_TOKEN_FILE")
        try:
            parsed = urlsplit(url)
            if (
                parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.port == 0
                or parsed.username is not None or parsed.password is not None
                or parsed.query or parsed.fragment or parsed.path not in {"", "/"}
                or any(character.isspace() for character in url)
            ):
                raise ValueError
        except ValueError:
            raise GraphServiceError("Set GRAPH_SERVICE_URL to a private HTTP service URL") from None
        if token and token_file:
            raise GraphServiceError("Set only one of GRAPH_SERVICE_TOKEN and GRAPH_SERVICE_TOKEN_FILE")
        if token_file:
            try:
                token = Path(token_file).read_text(encoding="utf-8").strip()
            except (OSError, UnicodeError):
                raise GraphServiceError("Could not read GRAPH_SERVICE_TOKEN_FILE") from None
        if len(token) < 32 or not all(33 <= ord(character) <= 126 for character in token):
            raise GraphServiceError("Set a valid GRAPH_SERVICE_TOKEN or GRAPH_SERVICE_TOKEN_FILE")
        try:
            timeout = float(config.get("GRAPH_SERVICE_TIMEOUT", 65))
            if not math.isfinite(timeout) or not 0 < timeout <= 610:
                raise ValueError
        except (TypeError, ValueError):
            raise GraphServiceError("GRAPH_SERVICE_TIMEOUT must be a positive number up to 610 seconds") from None
        return cls(url.rstrip("/"), token, timeout)

    def for_project(self, graph_id: str) -> "ProjectGraphClient":
        if (
            not isinstance(graph_id, str) or not graph_id.strip() or len(graph_id) > 256
            or any(ord(character) < 32 or ord(character) == 127 for character in graph_id)
        ):
            raise ValueError("A valid graph_id is required")
        try:
            graph_id.encode("utf-8")
        except UnicodeEncodeError:
            raise ValueError("A valid graph_id is required") from None
        return ProjectGraphClient(self, graph_id)


@dataclass(frozen=True)
class ProjectGraphClient:
    service: GraphServiceClient
    graph_id: str

    def ingest(self, operation: str, payload: dict[str, Any]) -> dict[str, Any]:
        return self._call("ingestion", operation, payload)

    def read(self, operation: str, payload: dict[str, Any]) -> dict[str, Any]:
        return self._call("reads", operation, payload)

    def _call(self, area: str, operation: str, payload: dict[str, Any]) -> dict[str, Any]:
        if not re.fullmatch(r"[a-z][a-z0-9_-]{0,63}", operation):
            raise ValueError("Invalid graph operation")
        try:
            # Each synchronous call owns its connection and can run on any Flask worker.
            with httpx.Client(timeout=self.service.timeout, trust_env=False) as client:
                response = client.post(
                    f"{self.service.url}/v1/{area}/{operation}",
                    headers={"Authorization": f"Bearer {self.service.token}"},
                    json={"graph_id": self.graph_id, "payload": payload},
                )
        except httpx.TimeoutException:
            raise GraphServiceError("Graph request timed out", code="graph_timeout") from None
        except httpx.HTTPError:
            raise GraphServiceError("Graph service is unavailable", code="graph_unavailable") from None
        try:
            result = response.json()
        except (ValueError, RecursionError):
            result = None
        if response.is_error:
            code = result.get("error") if isinstance(result, dict) else None
            if not isinstance(code, str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", code):
                code = "graph_operation_failed"
            raise GraphServiceError("Graph operation failed", status=response.status_code, code=code)
        if not response.is_success or not isinstance(result, dict):
            raise GraphServiceError("Invalid graph service response", code="invalid_response")
        return result
