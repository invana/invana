"""Signing in, staying signed in, API keys and roles."""

from collections.abc import Callable

from fastapi import FastAPI
from fastapi.testclient import TestClient

from invana.api.auth.deps import AdminPrincipal
from invana.api.auth.routes import REFRESH_COOKIE
from invana.backend.access.identity.models import Role
from tests.conftest import Account


def _sign_in(client: TestClient, account: Account) -> str:
    response = client.post("/api/auth/login", json={"username": account.username, "password": account.password})
    assert response.status_code == 200, response.text
    return response.json()["access_token"]


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_sign_in_then_read_me(client: TestClient, add_user: Callable[..., Account]) -> None:
    token = _sign_in(client, add_user("ada"))

    response = client.get("/api/auth/me", headers=_bearer(token))

    assert response.status_code == 200
    assert response.json()["username"] == "ada"
    assert response.json()["role"] == "member"


def test_wrong_password_and_unknown_user_fail_alike(client: TestClient, add_user: Callable[..., Account]) -> None:
    add_user("ada")

    wrong = client.post("/api/auth/login", json={"username": "ada", "password": "not-the-password"})
    unknown = client.post("/api/auth/login", json={"username": "nobody", "password": "not-the-password"})

    assert wrong.status_code == unknown.status_code == 401
    assert wrong.headers["WWW-Authenticate"] == "Bearer"
    assert wrong.json()["detail"] == unknown.json()["detail"] == "Invalid username or password."


def test_reusing_a_spent_refresh_token_ends_the_session(client: TestClient, add_user: Callable[..., Account]) -> None:
    _sign_in(client, add_user("ada"))
    first = client.cookies[REFRESH_COOKIE]

    rotated = client.post("/api/auth/refresh")
    second = client.cookies[REFRESH_COOKIE]
    assert rotated.status_code == 200
    assert second != first

    client.cookies.clear()
    reused = client.post("/api/auth/refresh", headers={"Cookie": f"{REFRESH_COOKIE}={first}"})
    after_reuse = client.post("/api/auth/refresh", headers={"Cookie": f"{REFRESH_COOKIE}={second}"})
    assert reused.status_code == 401
    assert after_reuse.status_code == 401


def test_an_api_key_works_until_revoked(client: TestClient, add_user: Callable[..., Account]) -> None:
    token = _sign_in(client, add_user("ada"))
    created = client.post("/api/auth/api-keys", json={"name": "nightly import"}, headers=_bearer(token)).json()
    key = created["key"]
    assert key.startswith("inv_")

    assert client.get("/api/auth/me", headers=_bearer(key)).json()["username"] == "ada"

    revoked = client.delete(f"/api/auth/api-keys/{created['id']}", headers=_bearer(token))
    assert revoked.status_code == 204
    assert client.get("/api/auth/me", headers=_bearer(key)).status_code == 401


def test_a_member_is_refused_an_admin_route(app: FastAPI, add_user: Callable[..., Account]) -> None:
    @app.get("/admin-only")
    async def admin_only(principal: AdminPrincipal) -> str:
        return principal.username

    member, admin = add_user("ada"), add_user("grace", role=Role.ADMIN)
    with TestClient(app) as client:
        refused = client.get("/admin-only", headers=_bearer(_sign_in(client, member)))
        allowed = client.get("/admin-only", headers=_bearer(_sign_in(client, admin)))

    assert refused.status_code == 403
    assert refused.json()["code"] == "permission_denied"
    assert allowed.json() == "grace"
