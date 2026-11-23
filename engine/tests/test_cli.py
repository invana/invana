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


def test_users_create_makes_a_user_who_can_sign_in_and_set_role_changes_their_role(
    on_test_database: None, client: TestClient
) -> None:
    result = runner.invoke(
        app,
        ["users", "create", "--username", "Grace", "--email", "grace@example.com", "--role", "admin"],
        input="grace-password-123\ngrace-password-123\n",
    )
    changed = runner.invoke(app, ["users", "set-role", "--username", "grace", "--role", "modeller"])
    unknown = runner.invoke(app, ["users", "set-role", "--username", "grace", "--role", "member"])

    assert result.exit_code == 0, result.output
    assert "Created admin grace." in result.stdout
    assert changed.exit_code == 0 and "grace is now modeller." in changed.stdout
    assert unknown.exit_code != 0
    response = client.post("/api/auth/login", json={"username": "grace", "password": "grace-password-123"})
    assert response.status_code == 200
    assert response.json()["user"]["role"] == "modeller"
