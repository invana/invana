"""Errors leave the API as problem+json carrying the request id."""

import uuid

from fastapi import FastAPI
from fastapi.testclient import TestClient

from invana.backend.core.errors import NotFound


def test_an_invana_error_keeps_its_status_code_and_request_id(app: FastAPI) -> None:
    @app.get("/raises-not-found")
    async def raises_not_found() -> None:
        raise NotFound("No graph named 'x'.")

    request_id = str(uuid.uuid4())
    with TestClient(app) as client:
        response = client.get("/raises-not-found", headers={"X-Request-ID": request_id})

    assert response.status_code == 404
    assert response.headers["X-Request-ID"] == request_id
    assert response.json() == {
        "type": "https://invana.io/errors/not_found",
        "title": "Not found",
        "status": 404,
        "detail": "No graph named 'x'.",
        "code": "not_found",
        "request_id": request_id,
    }


def test_an_unexpected_error_is_a_500_without_detail(app: FastAPI) -> None:
    @app.get("/raises-runtime-error")
    async def raises_runtime_error() -> None:
        raise RuntimeError("secret internals")

    with TestClient(app) as client:
        response = client.get("/raises-runtime-error", headers={"X-Request-ID": "not-a-uuid"})

    body = response.json()
    assert response.status_code == 500
    assert body["code"] == "internal_error"
    assert "secret internals" not in response.text
    assert body["request_id"] == response.headers["X-Request-ID"] != "not-a-uuid"
