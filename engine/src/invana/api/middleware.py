"""Per-request context: the request id, and the last line of error handling.

``RequestContextMiddleware`` is pure ASGI, so it works for streaming (SSE)
responses too. For each HTTP request it:

- takes ``X-Request-ID`` when it is a valid UUID, otherwise mints a UUIDv7;
- stores it on ``request.state.request_id`` and binds it to the log context;
- echoes it on the response's ``X-Request-ID`` header;
- turns any exception nothing else handled into a logged 500 problem+json.
"""

import uuid

import structlog
from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from invana.api.errors import problem_response
from invana.backend.core.errors import InvanaError
from invana.backend.core.logging import get_logger

REQUEST_ID_HEADER = "X-Request-ID"

log = get_logger(__name__)


def _request_id(header: str | None) -> str:
    if header:
        try:
            return str(uuid.UUID(header))
        except ValueError:
            pass
    return str(uuid.uuid7())


class RequestContextMiddleware:
    """Give every HTTP request an id, and never let an error leave without a response."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request_id = _request_id(Headers(scope=scope).get(REQUEST_ID_HEADER))
        scope.setdefault("state", {})["request_id"] = request_id
        response_started = False

        async def send_with_id(message: Message) -> None:
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
                MutableHeaders(scope=message).append(REQUEST_ID_HEADER, request_id)
            await send(message)

        with structlog.contextvars.bound_contextvars(request_id=request_id):
            try:
                await self.app(scope, receive, send_with_id)
            except Exception:
                log.exception("unhandled_error", path=scope["path"])
                if response_started:
                    raise
                response = problem_response(InvanaError, "An unexpected error occurred.", request_id)
                await response(scope, receive, send_with_id)
