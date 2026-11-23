"""The ArcadeDB connector is read from its manifest and answers from a real ArcadeDB.

Runs against the compose ``arcadedb-test`` service (``docker compose --profile test up -d arcadedb-test``).
"""

import asyncio
import os

from invana.backend.connectors.registry import connector_registry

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
