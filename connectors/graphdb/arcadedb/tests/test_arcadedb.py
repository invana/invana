"""The ArcadeDB connector is read from its manifest and answers from a real ArcadeDB.

Runs against the compose ``arcadedb-test`` service (``docker compose --profile test up -d arcadedb-test``).
"""

import asyncio
import os

import pytest
from invana.backend.connectors.registry import connector_registry
from invana.backend.core.errors import SourceRefused

URL = os.environ.get("INVANA_TEST_ARCADEDB_URL", "ws://localhost:8184/gremlin")

ArcadeDBConnector = connector_registry.get("arcadedb").connector()


def test_the_manifest_names_the_connector() -> None:
    installed = connector_registry.get("arcadedb")
    assert installed.manifest.title == "ArcadeDB"
    assert ArcadeDBConnector.manifest is installed.manifest


def test_the_server_answers() -> None:
    async def run() -> bool:
        connector = ArcadeDBConnector.from_values({"url": URL, "username": "root", "password": "testpassword"})
        await connector.open()
        try:
            return (await connector.check()).ok
        finally:
            await connector.close()

    assert asyncio.run(run())


HTTP_URL = os.environ.get("INVANA_TEST_ARCADEDB_HTTP_URL", "http://localhost:2481")


def _connector(**overrides: str):
    values = {"url": URL, "http_url": HTTP_URL, "username": "root", "password": "testpassword", **overrides}
    return ArcadeDBConnector.from_values(values)


def test_sql_returns_result_rows() -> None:
    async def run() -> list:
        connector = _connector()
        await connector.open()
        try:
            return await connector.sql("SELECT name FROM schema:types")
        finally:
            await connector.close()

    assert isinstance(asyncio.run(run()), list)


def test_sql_refuses_a_bad_command() -> None:
    async def run() -> None:
        connector = _connector()
        await connector.open()
        try:
            await connector.sql("SELEC nope")
        finally:
            await connector.close()

    with pytest.raises(SourceRefused):
        asyncio.run(run())
