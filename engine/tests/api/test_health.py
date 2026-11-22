"""The probes report the process and its database."""

from fastapi.testclient import TestClient

from invana import __version__
from invana.api.app import create_app
from invana.backend.core.config import Settings


def test_health_reports_the_version(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": __version__}


def test_ready_when_the_database_answers(client: TestClient) -> None:
    response = client.get("/health/ready")
    assert response.status_code == 200
    assert response.json() == {"status": "ready"}


def test_not_ready_when_the_database_is_unreachable() -> None:
    settings = Settings(env="test", database_url="postgresql+asyncpg://u:p@127.0.0.1:1/none", _env_file=None)
    with TestClient(create_app(settings)) as client:
        response = client.get("/health/ready")
    assert response.status_code == 503
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["code"] == "not_ready"
