"""The Neo4j connector registers itself and reads a real Neo4j.

Runs against the compose ``neo4j-test`` service (``docker compose --profile test up -d``).
"""

import asyncio
import os

from invana.backend.connectors.registry import connector_registry

from invana_neo4j import Neo4jConnector

URI = os.environ.get("INVANA_TEST_NEO4J_URI", "bolt://localhost:7688")


def test_installing_the_package_registers_the_kind() -> None:
    assert connector_registry.get("neo4j") is Neo4jConnector


def test_counts_come_from_neo4j() -> None:
    async def run() -> dict[str, int]:
        connector = Neo4jConnector.from_values({"uri": URI, "password": "testpassword"})
        await connector.open()
        try:
            check = await connector.check()
            assert check.ok and check.version and check.version.startswith("Neo4j/")
            return await connector.label_counts()
        finally:
            await connector.close()

    assert isinstance(asyncio.run(run()), dict)
