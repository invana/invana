"""Every error response is RFC 9457 problem+json.

``problem_response`` builds the body; ``install_error_handlers`` maps
``InvanaError`` and request validation errors onto it. Unexpected exceptions are
caught one layer out, by ``RequestContextMiddleware``, so they still carry the
request id::

    {"type": "https://invana.io/errors/not_found", "title": "Not found",
     "status": 404, "detail": "No graph named 'x'.", "code": "not_found",
     "request_id": "0193…"}
"""

from typing import Any

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from invana.backend.core.errors import InvanaError, ValidationFailed

PROBLEM_JSON = "application/problem+json"
ERROR_TYPE_BASE = "https://invana.io/errors/"


def problem_response(error: type[InvanaError], detail: str, request_id: str, **extra: Any) -> JSONResponse:
    """Render ``error``'s status, code and title, plus ``detail``, as problem+json."""
    body = {
        "type": ERROR_TYPE_BASE + error.code,
        "title": error.title,
        "status": error.status,
        "detail": detail,
        "code": error.code,
        "request_id": request_id,
        **extra,
    }
    return JSONResponse(
        jsonable_encoder(body), status_code=error.status, media_type=PROBLEM_JSON, headers=error.headers
    )


async def _invana_error(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, InvanaError)
    return problem_response(type(exc), exc.detail, request.state.request_id)


async def _validation_error(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)
    return problem_response(
        ValidationFailed, "The request is not valid.", request.state.request_id, errors=exc.errors()
    )


def install_error_handlers(app: FastAPI) -> None:
    """Register the problem+json handlers on ``app``."""
    app.add_exception_handler(InvanaError, _invana_error)
    app.add_exception_handler(RequestValidationError, _validation_error)
