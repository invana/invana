"""Signing in, staying signed in, API keys, a user's own profile, and the operator's commands."""

import asyncio
from collections.abc import Callable
from datetime import timedelta

from fastapi.testclient import TestClient
from sqlalchemy import update

from invana.api.auth.routes import REFRESH_COOKIE
from invana.backend.access.identity.models import UsernameHistory
from invana.backend.access.identity.users import set_active, set_password
from invana.backend.core.config import Settings
from invana.backend.core.db import Database, utcnow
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
    assert "role" not in response.json() and "is_platform_admin" not in response.json()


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


def test_a_new_password_ends_other_sessions_at_once_and_leaves_api_keys_working(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    account = add_user("ada")
    there = _bearer(_sign_in(client, account))
    there_cookie = client.cookies[REFRESH_COOKIE]
    client.cookies.clear()
    here = _bearer(_sign_in(client, account))
    here_cookie = client.cookies[REFRESH_COOKIE]
    key = client.post("/api/auth/api-keys", json={"name": "nightly import"}, headers=here).json()["key"]

    wrong = client.post(
        "/api/auth/password",
        json={"current_password": "nope-nope-nope", "new_password": "a-new-password-1"},
        headers=here,
    )
    assert wrong.status_code == 403
    assert client.get("/api/auth/me", headers=there).status_code == 200  # a refused change ends nothing

    changed = client.post(
        "/api/auth/password",
        json={"current_password": account.password, "new_password": "a-new-password-1"},
        headers=here,
    )
    assert changed.status_code == 204

    # The other session must sign in again, without waiting for its access token to expire.
    assert client.get("/api/auth/me", headers=there).status_code == 401
    assert client.get("/api/graphs", headers=there).status_code == 401
    client.cookies.clear()
    renewed = client.post("/api/auth/refresh", headers={"Cookie": f"{REFRESH_COOKIE}={there_cookie}"})
    assert renewed.status_code == 401

    # This session goes on, and so does the API key.
    assert client.get("/api/auth/me", headers=here).status_code == 200
    kept = client.post("/api/auth/refresh", headers={"Cookie": f"{REFRESH_COOKIE}={here_cookie}"})
    assert kept.status_code == 200
    assert client.get("/api/auth/me", headers=_bearer(kept.json()["access_token"])).status_code == 200
    assert client.get("/api/auth/me", headers=_bearer(key)).status_code == 200

    # A sign-in with the new password, moments after the change, is not one of the ended ones.
    client.cookies.clear()
    again = client.post("/api/auth/login", json={"username": "ada", "password": "a-new-password-1"})
    assert again.status_code == 200
    assert client.get("/api/auth/me", headers=_bearer(again.json()["access_token"])).status_code == 200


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


def test_a_user_changes_their_display_name_but_nothing_that_is_not_theirs(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    headers = _bearer(_sign_in(client, add_user("ada")))

    renamed = client.patch("/api/auth/me", json={"display_name": "  Ada L.  "}, headers=headers)
    refused = client.patch("/api/auth/me", json={"is_active": False}, headers=headers)

    assert renamed.status_code == 200
    assert client.get("/api/auth/me", headers=headers).json()["display_name"] == "Ada L."
    assert refused.status_code == 422


def test_a_rename_keeps_the_old_name_reserved_and_signing_in_and_waits_thirty_days(
    client: TestClient, add_user: Callable[..., Account], settings: Settings
) -> None:
    ada = add_user("ada")
    add_user("grace")
    headers = _bearer(_sign_in(client, ada))

    no_password = client.patch("/api/auth/me", json={"username": "ada-l"}, headers=headers)
    taken = client.patch("/api/auth/me", json={"username": "grace", "current_password": ada.password}, headers=headers)
    renamed = client.patch(
        "/api/auth/me", json={"username": "ada-l", "current_password": ada.password}, headers=headers
    )
    again = client.patch("/api/auth/me", json={"username": "ada-m", "current_password": ada.password}, headers=headers)

    assert no_password.status_code == 403
    assert taken.status_code == 409 and taken.json()["code"] == "username_taken"
    assert renamed.status_code == 200 and renamed.json()["username"] == "ada-l"
    assert again.status_code == 429 and again.json()["code"] == "username_rename_limit"
    assert client.post("/api/auth/login", json={"username": "ada", "password": ada.password}).status_code == 200
    assert client.post("/api/auth/login", json={"username": "ada-l", "password": ada.password}).status_code == 200

    async def age() -> None:  # a month passes
        database = Database(settings)
        try:
            async with database.session() as session:
                await session.execute(update(UsernameHistory).values(changed_at=utcnow() - timedelta(days=31)))
        finally:
            await database.dispose()

    asyncio.run(age())
    back = client.patch("/api/auth/me", json={"username": "ada", "current_password": ada.password}, headers=headers)
    assert back.status_code == 200 and back.json()["username"] == "ada"  # their own old name is theirs to take back
    new_user = client.patch(
        "/api/auth/me", json={"username": "ada-l", "current_password": ada.password}, headers=headers
    )
    assert new_user.status_code == 429  # and renaming again starts the wait again


def test_a_user_changes_their_email_with_the_current_password_to_one_nobody_else_has(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    ada = add_user("ada")
    add_user("grace")
    headers = _bearer(_sign_in(client, ada))

    wrong = client.patch(
        "/api/auth/me", json={"email": "a@x.org", "current_password": "nope-nope-nope"}, headers=headers
    )
    taken = client.patch(
        "/api/auth/me", json={"email": "Grace@example.com", "current_password": ada.password}, headers=headers
    )
    changed = client.patch(
        "/api/auth/me", json={"email": "Ada.L@Example.com", "current_password": ada.password}, headers=headers
    )

    assert wrong.status_code == 403
    assert taken.status_code == 409 and taken.json()["code"] == "email_taken"
    assert changed.status_code == 200 and changed.json()["email"] == "ada.l@example.com"


def test_the_operator_sets_a_password_and_the_user_changes_it_before_anything_else(
    client: TestClient, add_user: Callable[..., Account], settings: Settings
) -> None:
    ada = add_user("ada")
    headers = _bearer(_sign_in(client, ada))

    async def operate(work: Callable) -> None:
        database = Database(settings)
        try:
            async with database.session() as session:
                await work(session)
        finally:
            await database.dispose()

    asyncio.run(operate(lambda session: set_password(session, "ada", "operator-set-password-1")))
    login = client.post("/api/auth/login", json={"username": "ada", "password": "operator-set-password-1"})
    headers = _bearer(login.json()["access_token"])
    refused = client.get("/api/graphs", headers=headers)
    me = client.get("/api/auth/me", headers=headers)
    changed = client.post(
        "/api/auth/password",
        json={"current_password": "operator-set-password-1", "new_password": "a-new-password-1"},
        headers=headers,
    )

    assert login.json()["user"]["must_change_password"] is True
    assert refused.status_code == 403 and refused.json()["code"] == "password_change_required"
    assert me.status_code == 200
    assert changed.status_code == 204
    assert client.get("/api/graphs", headers=headers).status_code == 200

    asyncio.run(operate(lambda session: set_active(session, "ada", False)))
    assert client.get("/api/graphs", headers=headers).status_code == 401  # off: every sign-in ends
