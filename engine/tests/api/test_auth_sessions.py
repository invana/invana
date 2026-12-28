"""Which session a request belongs to, read from its access token."""

import asyncio
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager

import asyncpg
from fastapi.testclient import TestClient
from httpx2 import Response
from sqlalchemy import make_url

from invana.api.auth.routes import REFRESH_COOKIE
from invana.backend.core.config import Settings
from invana.testing import Account

# Any number will do, as long as nothing else in the test database takes it.
HOLD = 72_001


@asynccontextmanager
async def _new_refresh_tokens_held(settings: Settings) -> AsyncIterator[asyncpg.Connection]:
    """Make each new refresh token wait, mid-transaction, until ``pg_advisory_unlock(HOLD)`` on the connection given."""
    url = make_url(settings.database_url).set(drivername="postgresql")
    database = await asyncpg.connect(url.render_as_string(hide_password=False))
    try:
        await database.execute(
            f"""
            CREATE FUNCTION hold_refresh_token() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN PERFORM pg_advisory_xact_lock_shared({HOLD}); RETURN NEW; END $$;
            CREATE TRIGGER hold_refresh_token BEFORE INSERT ON refresh_tokens
            FOR EACH ROW EXECUTE FUNCTION hold_refresh_token();
            """
        )
        await database.execute(f"SELECT pg_advisory_lock({HOLD})")
        yield database
    finally:
        await database.execute("SELECT pg_advisory_unlock_all()")
        await database.execute("DROP TRIGGER IF EXISTS hold_refresh_token ON refresh_tokens")
        await database.execute("DROP FUNCTION IF EXISTS hold_refresh_token()")
        await database.close()


async def _until_waiting(database: asyncpg.Connection, count: int, request: asyncio.Task[Response]) -> None:
    """Return once ``count`` transactions wait on a lock, or ``request`` has been answered."""
    waiting = "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() AND wait_event_type = 'Lock'"
    async with asyncio.timeout(10):
        while not request.done() and await database.fetchval(waiting) < count:
            await asyncio.sleep(0.01)


def test_a_new_password_keeps_the_session_that_changed_it_without_its_refresh_cookie(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    account = add_user("ada")

    def sign_in() -> dict[str, str]:
        login = client.post("/api/auth/login", json={"username": "ada", "password": account.password})
        client.cookies.clear()
        return {"Authorization": f"Bearer {login.json()['access_token']}"}

    there, here = sign_in(), sign_in()

    changed = client.post(
        "/api/auth/password",
        json={"current_password": account.password, "new_password": "a-new-password-1"},
        headers=here,
    )

    assert changed.status_code == 204
    assert client.get("/api/auth/me", headers=here).status_code == 200
    assert client.get("/api/auth/me", headers=there).status_code == 401


def test_a_session_renewed_while_the_password_changes_is_ended_too(
    client: TestClient, add_user: Callable[..., Account], settings: Settings
) -> None:
    account = add_user("ada")

    def sign_in() -> tuple[dict[str, str], str]:
        login = client.post("/api/auth/login", json={"username": "ada", "password": account.password})
        cookie = client.cookies[REFRESH_COOKIE]
        client.cookies.clear()
        return {"Authorization": f"Bearer {login.json()['access_token']}"}, cookie

    def refresh(cookie: str) -> Response:
        client.cookies.clear()
        return client.post("/api/auth/refresh", headers={"Cookie": f"{REFRESH_COOKIE}={cookie}"})

    (there, there_cookie), (here, here_cookie) = sign_in(), sign_in()
    key = client.post("/api/auth/api-keys", json={"name": "nightly import"}, headers=here).json()["key"]

    def change_password() -> Response:
        return client.post(
            "/api/auth/password",
            json={"current_password": account.password, "new_password": "a-new-password-1"},
            headers={**here, "Cookie": f"{REFRESH_COOKIE}={here_cookie}"},
        )

    async def at_the_same_moment() -> tuple[Response, Response]:
        async with _new_refresh_tokens_held(settings) as database:
            renewing = asyncio.create_task(asyncio.to_thread(refresh, there_cookie))
            await _until_waiting(database, 1, renewing)  # the renewal is under way and not yet saved
            assert not renewing.done()
            changing = asyncio.create_task(asyncio.to_thread(change_password))
            await _until_waiting(database, 2, changing)  # the change is done, or waits for the renewal
            await database.execute(f"SELECT pg_advisory_unlock({HOLD})")
            return await renewing, await changing

    renewed, changed = asyncio.run(at_the_same_moment())

    assert changed.status_code == 204, changed.text
    # The renewal is refused, or what it handed out is ended with the rest of that session.
    assert renewed.status_code in (200, 401), renewed.text
    if renewed.status_code == 200:
        successor = renewed.cookies[REFRESH_COOKIE]
        access = {"Authorization": f"Bearer {renewed.json()['access_token']}"}
        client.cookies.clear()
        assert client.get("/api/auth/me", headers=access).status_code == 401
        assert refresh(successor).status_code == 401
    client.cookies.clear()
    assert client.get("/api/auth/me", headers=there).status_code == 401

    # The session that changed the password goes on, and so does the API key.
    assert client.get("/api/auth/me", headers=here).status_code == 200
    assert refresh(here_cookie).status_code == 200
    client.cookies.clear()
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {key}"}).status_code == 200
