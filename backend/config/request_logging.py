import logging
from time import perf_counter
from uuid import uuid4

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from backend.config.logging import request_id_context

logger = logging.getLogger(__name__)


def _route_template(scope: Scope) -> str:
    route = scope.get("route")
    route_path = getattr(route, "path", None)
    if not isinstance(route_path, str):
        return "<unmatched>"
    if route_path == "/":
        return route_path

    path_segments = scope["path"].strip("/").split("/")
    route_segments = route_path.strip("/").split("/")
    prefix_segments = path_segments[: -len(route_segments)]
    for key, value in scope.get("path_params", {}).items():
        text = str(getattr(value, "value", value))
        prefix_segments = [
            f"{{{key}}}" if segment == text else segment for segment in prefix_segments
        ]
    return "/" + "/".join([*prefix_segments, *route_segments])


class RequestLoggingMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request_id = uuid4().hex
        token = request_id_context.set(request_id)
        scope.setdefault("state", {})["request_id"] = request_id
        started = perf_counter()
        status_code = 500

        async def send_with_request_id(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = int(message["status"])
                MutableHeaders(scope=message)["X-Request-ID"] = request_id
            await send(message)

        try:
            await self.app(scope, receive, send_with_request_id)
        finally:
            try:
                if scope["path"] != "/health" or status_code >= 500:
                    logger.log(
                        logging.ERROR if status_code >= 500 else logging.INFO,
                        "HTTP request completed",
                        extra={
                            "event": "http.request",
                            "http_method": scope["method"],
                            "http_route": _route_template(scope),
                            "http_status": status_code,
                            "duration_ms": round((perf_counter() - started) * 1000, 2),
                        },
                    )
            finally:
                request_id_context.reset(token)
