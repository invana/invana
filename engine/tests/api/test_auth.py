"""Signing in, staying signed in, API keys and roles."""

from collections.abc import Callable

from fastapi import FastAPI
from fastapi.testclient import TestClient

from invana.api.auth.deps import AdminPrincipal
from invana.api.auth.routes import REFRESH_COOKIE
from invana.backend.access.roles import Role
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
    assert response.json()["role"] == "analyst"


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


def test_an_analyst_is_refused_an_admin_route(app: FastAPI, add_user: Callable[..., Account]) -> None:
    @app.get("/admin-only")
    async def admin_only(principal: AdminPrincipal) -> str:
        return principal.username

    analyst, admin = add_user("ada"), add_user("grace", role=Role.ADMIN)
    with TestClient(app) as client:
        refused = client.get("/admin-only", headers=_bearer(_sign_in(client, analyst)))
        allowed = client.get("/admin-only", headers=_bearer(_sign_in(client, admin)))

    assert refused.status_code == 403
    assert refused.json()["code"] == "permission_denied"
    assert allowed.json() == "grace"


def test_a_user_renames_themselves_but_cannot_change_email_or_role(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    headers = _bearer(_sign_in(client, add_user("ada")))

    renamed = client.patch("/api/auth/me", json={"display_name": "  Ada L.  "}, headers=headers)
    refused = client.patch("/api/auth/me", json={"display_name": "Ada", "role": "admin"}, headers=headers)

    assert renamed.status_code == 200
    assert client.get("/api/auth/me", headers=headers).json()["display_name"] == "Ada L."
    assert refused.status_code == 422


def test_changing_a_password_needs_the_current_one_and_ends_other_sign_ins(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    account = add_user("ada")
    headers = _bearer(_sign_in(client, account))
    here = client.cookies[REFRESH_COOKIE]

    wrong = client.post(
        "/api/auth/password",
        json={"current_password": "nope-nope-nope", "new_password": "a-new-password-1"},
        headers=headers,
    )
    changed = client.post(
        "/api/auth/password",
        json={"current_password": account.password, "new_password": "a-new-password-1"},
        headers=headers,
    )

    assert wrong.status_code == 403
    assert changed.status_code == 204
    assert client.cookies[REFRESH_COOKIE] == here
    assert client.post("/api/auth/refresh").status_code == 200  # this sign-in stays
    login = client.post("/api/auth/login", json={"username": "ada", "password": "a-new-password-1"})
    assert login.status_code == 200


def test_a_user_deactivates_themselves_and_their_key_stops_working(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    headers = _bearer(_sign_in(client, add_user("ada")))
    key = client.post("/api/auth/api-keys", json={"name": "notebook"}, headers=headers).json()["key"]

    wrong = client.post("/api/auth/deactivate", json={"username": "someone-else"}, headers=headers)
    done = client.post("/api/auth/deactivate", json={"username": "ada"}, headers=headers)

    assert wrong.status_code == 422
    assert done.status_code == 204
    assert client.get("/api/auth/me", headers=_bearer(key)).status_code == 401
    assert client.get("/api/auth/me", headers=headers).status_code == 401


def test_the_last_active_admin_cannot_deactivate_themselves(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    headers = _bearer(_sign_in(client, add_user("grace", role=Role.ADMIN)))

    refused = client.post("/api/auth/deactivate", json={"username": "grace"}, headers=headers)

    assert refused.status_code == 409
    assert refused.json()["code"] == "last_admin"
    assert client.get("/api/auth/me", headers=headers).status_code == 200

    add_user("lin", role=Role.ADMIN)
    assert client.post("/api/auth/deactivate", json={"username": "grace"}, headers=headers).status_code == 204


def test_a_user_reads_their_own_sign_ins_and_failed_attempts_never_another_users(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    add_user("lin")
    client.post("/api/auth/login", json={"username": "lin", "password": "not-the-password"})
    account = add_user("ada")
    client.post("/api/auth/login", json={"username": "ada", "password": "not-the-password"})
    headers = _bearer(_sign_in(client, account))

    listed = client.get("/api/auth/sign-ins", headers=headers).json()

    assert [s["outcome"] for s in listed["sign_ins"]] == ["allowed", "denied"]
    assert listed["total"] == 2


def test_me_says_whether_the_user_is_the_last_active_admin(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    headers = _bearer(_sign_in(client, add_user("grace", role=Role.ADMIN)))
    assert client.get("/api/auth/me", headers=headers).json()["last_admin"] is True

    add_user("lin", role=Role.ADMIN)
    assert client.get("/api/auth/me", headers=headers).json()["last_admin"] is False
