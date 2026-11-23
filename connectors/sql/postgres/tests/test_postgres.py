"""Both kinds are read from their manifests and answer from a real database.

Runs against the compose ``postgres-test`` service (``docker compose --profile test up -d postgres-test``).
"""

import asyncio
import os

import pytest
from invana.backend.connectors.registry import connector_registry

DATABASE = {
    "host": os.environ.get("INVANA_TEST_POSTGRES_HOST", "localhost"),
    "port": int(os.environ.get("INVANA_TEST_POSTGRES_PORT", "5433")),
    "database": "datasets",
    "password": "testpassword",
    "ssl": "disable",
}


@pytest.mark.parametrize(("kind", "title"), [("postgres", "PostgreSQL"), ("timescaledb", "TimescaleDB")])
def test_the_manifest_names_the_connector_and_the_database_answers(kind: str, title: str) -> None:
    installed = connector_registry.get(kind)
    cls = installed.connector()

    async def run() -> str | None:
        connector = cls.from_values(DATABASE)
        await connector.open()
        try:
            check = await connector.check()
            assert check.ok, check.error
            return check.version
        finally:
            await connector.close()

    assert installed.manifest.title == title and cls.manifest is installed.manifest
    assert (asyncio.run(run()) or "").startswith(title)
