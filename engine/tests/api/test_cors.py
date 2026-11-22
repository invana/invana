"""Only the configured Studio origins may call the API with credentials."""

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
