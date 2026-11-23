"""The Memgraph connector is read from its manifest and answers from a real Memgraph.

Runs against the compose ``memgraph-test`` service (``docker compose --profile test up -d memgraph-test``).
"""

import asyncio
import os

from invana.backend.connectors.registry import connector_registry

URI = os.environ.get("INVANA_TEST_MEMGRAPH_URI", "bolt://localhost:7689")

MemgraphConnector = connector_registry.get("memgraph").connector()


def test_the_manifest_names_the_connector() -> None:
    installed = connector_registry.get("memgraph")
    assert installed.manifest.title == "Memgraph"
    assert MemgraphConnector.manifest is installed.manifest


def test_the_server_answers() -> None:
    async def run() -> bool:
        connector = MemgraphConnector.from_values({"uri": URI, "username": "", "password": ""})
        await connector.open()
        try:
            return (await connector.check()).ok
        finally:
            await connector.close()

    assert asyncio.run(run())
