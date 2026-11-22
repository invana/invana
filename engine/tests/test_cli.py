"""The ``invana`` command line answers its commands and rejects unknown ones."""

import asyncio

import asyncpg
import pytest
from sqlalchemy import make_url
from typer.testing import CliRunner

from invana import __version__
from invana.backend.core.config import get_settings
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


def test_migrate_brings_the_database_to_head(database_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INVANA_DATABASE_URL", database_url)
    get_settings.cache_clear()
    try:
        result = runner.invoke(app, ["migrate"])
    finally:
        get_settings.cache_clear()

    assert result.exit_code == 0, result.output
    assert asyncio.run(_current_revision(database_url)) == "0b7e3c1a9f42"
