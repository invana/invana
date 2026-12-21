"""Only the configured Studio origins may call the API with credentials."""

from fastapi import FastAPI
from fastapi.testclient import TestClient

PREFLIGHT = {"Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "content-type"}


def test_the_studio_origin_may_call_with_credentials(client: TestClient) -> None:
    response = client.options("/api/auth/login", headers={"Origin": "http://localhost:8300", **PREFLIGHT})
    assert response.status_code == 200
    assert response.headers["Access-Control-Allow-Origin"] == "http://localhost:8300"
    assert response.headers["Access-Control-Allow-Credentials"] == "true"


def test_another_origin_is_refused(client: TestClient) -> None:
    response = client.options("/api/auth/login", headers={"Origin": "https://elsewhere.example", **PREFLIGHT})
    assert "Access-Control-Allow-Origin" not in response.headers


def test_an_unhandled_error_still_carries_the_cors_headers(app: FastAPI, client: TestClient) -> None:
    """Studio reads a bug as a 500 with its reference, never as an engine that gave no answer."""

    @app.get("/api/__test_unhandled")
    async def unhandled() -> None:
        raise RuntimeError("a bug")

    response = client.get("/api/__test_unhandled", headers={"Origin": "http://localhost:8300"})
    assert response.status_code == 500
    assert response.headers["Access-Control-Allow-Origin"] == "http://localhost:8300"
    assert response.headers["X-Request-ID"]
