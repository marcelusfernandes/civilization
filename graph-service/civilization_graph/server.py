import asyncio
from contextlib import asynccontextmanager
from hmac import compare_digest
import json
import logging

from starlette.applications import Starlette
from starlette.requests import ClientDisconnect, Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from . import ingestion, reads
from .protocol import OperationError
from .runtime import GraphRuntime, RuntimeUnavailable, valid_project_id
from .settings import Settings

logger = logging.getLogger(__name__)
MAX_REQUEST_BYTES = 50 * 1024 * 1024


def error(status: int, code: str) -> JSONResponse:
    return JSONResponse({"error": code}, status_code=status)


def create_app(settings: Settings | None = None, runtime: GraphRuntime | None = None) -> Starlette:
    if settings is None:
        settings = Settings.from_env()
    if runtime is None:
        runtime = GraphRuntime(settings)
    operations = {"ingestion": ingestion.OPERATIONS, "reads": reads.OPERATIONS}
    authorization = ("Bearer " + settings.token).encode("utf-8")

    @asynccontextmanager
    async def lifespan(app):
        try:
            await runtime.start()
        except Exception as exc:
            # Exception text from upstream clients can contain credentials or endpoints.
            raise RuntimeError(f"Graph initialization failed ({type(exc).__name__})") from None
        try:
            yield
        finally:
            try:
                await runtime.close()
            except Exception as exc:
                raise RuntimeError(f"Graph shutdown failed ({type(exc).__name__})") from None

    async def readiness(request: Request) -> JSONResponse:
        try:
            if await runtime.ready():
                return JSONResponse({"status": "ready"})
        except Exception as exc:
            logger.warning("Graph readiness failed (%s)", type(exc).__name__)
        return error(503, "graph_unavailable")

    async def run_operation(request: Request) -> JSONResponse:
        header = request.headers.get("authorization", "").encode("latin-1")
        if not compare_digest(header, authorization):
            return error(401, "unauthorized")
        handlers = operations[request.path_params["area"]]
        handler = handlers.get(request.path_params["operation"])
        if handler is None:
            return error(404, "unknown_operation")

        try:
            async with asyncio.timeout(settings.operation_timeout):
                body = bytearray()
                async for chunk in request.stream():
                    if len(body) + len(chunk) > MAX_REQUEST_BYTES:
                        return error(413, "request_too_large")
                    body.extend(chunk)
                try:
                    envelope = json.loads(body)
                except (ValueError, RecursionError):
                    return error(400, "invalid_request")
                if (
                    not isinstance(envelope, dict) or set(envelope) != {"graph_id", "payload"}
                    or not valid_project_id(envelope["graph_id"])
                    or not isinstance(envelope["payload"], dict)
                ):
                    return error(400, "invalid_scope_or_payload")
                project = runtime.for_project(envelope["graph_id"])
                return JSONResponse(await handler(project, envelope["payload"]))
        except ClientDisconnect:
            return error(400, "invalid_request")
        except RuntimeUnavailable:
            return error(503, "graph_unavailable")
        except OperationError as exc:
            return error(exc.status, exc.code)
        except TimeoutError:
            return error(504, "graph_timeout")
        except Exception as exc:
            logger.warning("Graph operation failed (%s)", type(exc).__name__)
            return error(502, "graph_operation_failed")

    def routes_for(area):
        async def dispatch(request):
            request.path_params["area"] = area
            return await run_operation(request)

        return Route(f"/v1/{area}/{{operation}}", dispatch, methods=["POST"])

    return Starlette(
        lifespan=lifespan,
        routes=[Route("/ready", readiness), *(routes_for(area) for area in operations)],
    )
