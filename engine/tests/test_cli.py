"""The ``invana`` command line answers its commands and rejects unknown ones."""

import asyncio

import asyncpg
import pytest
from alembic.script import ScriptDirectory
from fastapi.testclient import TestClient
from sqlalchemy import make_url
from typer.testing import CliRunner

from invana import __version__
from invana.backend.core.config import Settings, get_settings
from invana.backend.core.migrations import alembic_config
from invana.cli.main import app

runner = CliRunner()


def test_version_prints_the_installed_version() -> None:
    result = runner.invoke(app, ["version"])
    assert result.exit_code == 0
    assert result.stdout.strip() == __version__


def test_unknown_command_fails() -> None:
    result = runner.invoke(app, ["no-such-command"])
    assert result.exit_code != 0


async def _current_revision(url: str) -> str | None:
    server = make_url(url)
    connection = await asyncpg.connect(
        host=server.host, port=server.port, user=server.username, password=server.password, database=server.database
    )
    try:
        return await connection.fetchval("SELECT version_num FROM alembic_version")
    finally:
        await connection.close()


@pytest.fixture
def on_test_database(database_url: str, monkeypatch: pytest.MonkeyPatch):
    """Point the CLI's settings at the test database."""
    monkeypatch.setenv("INVANA_DATABASE_URL", database_url)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def test_migrate_brings_the_database_to_head(on_test_database: None, database_url: str, settings: Settings) -> None:
    result = runner.invoke(app, ["migrate"])

    head = ScriptDirectory.from_config(alembic_config(settings)).get_current_head()
    assert result.exit_code == 0, result.output
    assert asyncio.run(_current_revision(database_url)) == head


def test_users_create_makes_a_user_who_changes_the_password_and_set_active_switches_them(
    on_test_database: None, client: TestClient
) -> None:
    result = runner.invoke(
        app,
        ["users", "create", "--username", "Grace", "--email", "grace@example.com"],
        input="grace-password-123\ngrace-password-123\n",
    )
    response = client.post("/api/auth/login", json={"username": "grace", "password": "grace-password-123"})
    off = runner.invoke(app, ["users", "set-active", "--username", "grace", "--off"])
    refused = client.post("/api/auth/login", json={"username": "grace", "password": "grace-password-123"})
    on = runner.invoke(app, ["users", "set-active", "--username", "grace", "--on"])
    unknown = runner.invoke(app, ["users", "set-active", "--username", "nobody", "--on"])

    assert result.exit_code == 0, result.output
    assert "Created grace." in result.stdout
    assert response.status_code == 200 and response.json()["user"]["must_change_password"] is True
    assert off.exit_code == 0 and refused.status_code == 401
    assert on.exit_code == 0 and unknown.exit_code != 0
    assert (
        client.post("/api/auth/login", json={"username": "grace", "password": "grace-password-123"}).status_code == 200
    )


def test_users_create_forces_a_password_change_unless_told_not_to(on_test_database: None, client: TestClient) -> None:
    runner.invoke(
        app,
        ["users", "create", "--username", "own", "--email", "own@example.com", "--no-require-password-change"],
        input="own-password-123\nown-password-123\n",
    )
    runner.invoke(
        app,
        ["users", "create", "--username", "given", "--email", "given@example.com"],
        input="given-password-123\ngiven-password-123\n",
    )
    own = client.post("/api/auth/login", json={"username": "own", "password": "own-password-123"})
    given = client.post("/api/auth/login", json={"username": "given", "password": "given-password-123"})

    assert own.status_code == 200 and own.json()["user"]["must_change_password"] is False
    assert given.status_code == 200 and given.json()["user"]["must_change_password"] is True


def test_the_cli_makes_platform_admins_and_refuses_to_remove_the_last_one(
    on_test_database: None, client: TestClient
) -> None:
    password = "grace-password-123\ngrace-password-123\n"
    made = runner.invoke(
        app, ["users", "create", "--username", "grace", "--email", "g@example.com", "--admin"], input=password
    )
    plain = runner.invoke(
        app,
        ["users", "create", "--username", "ada", "--email", "a@example.com"],
        input=password.replace("grace", "ada"),
    )
    demoted = runner.invoke(app, ["users", "set-admin", "--username", "grace", "--off"])
    off = runner.invoke(app, ["users", "set-active", "--username", "grace", "--off"])
    promoted = runner.invoke(app, ["users", "set-admin", "--username", "ada", "--on"])
    now_ok = runner.invoke(app, ["users", "set-admin", "--username", "grace", "--off"])

    assert made.exit_code == 0 and plain.exit_code == 0, made.output + plain.output
    assert demoted.exit_code != 0 and "last active platform admin" in demoted.output
    assert off.exit_code != 0
    assert promoted.exit_code == 0 and now_ok.exit_code == 0 and "no longer a platform admin" in now_ok.stdout
    login = client.post("/api/auth/login", json={"username": "ada", "password": "ada-password-123"})
    assert login.json()["user"]["is_platform_admin"] is True
