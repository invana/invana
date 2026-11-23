"""The Neo4j connector is read from its manifest and reads a real Neo4j.

Runs against the compose ``neo4j-test`` service (``docker compose --profile test up -d``).
"""

import asyncio
import os

from invana.backend.connectors.registry import connector_registry

URI = os.environ.get("INVANA_TEST_NEO4J_URI", "bolt://localhost:7688")


Neo4jConnector = connector_registry.get("neo4j").connector()


def test_the_manifest_names_the_connector() -> None:
    installed = connector_registry.get("neo4j")
    assert installed.manifest.title == "Neo4j"
    assert Neo4jConnector.__name__ == "Neo4jConnector" and Neo4jConnector.manifest is installed.manifest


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
