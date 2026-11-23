"""The JanusGraph connector is read from its manifest and answers from a real JanusGraph.

Runs against the compose ``janusgraph-test`` service (``docker compose --profile test up -d janusgraph-test``).
"""

import asyncio
import os

from invana.backend.connectors.registry import connector_registry

URL = os.environ.get("INVANA_TEST_JANUSGRAPH_URL", "ws://localhost:8185/gremlin")

JanusGraphConnector = connector_registry.get("janusgraph").connector()


def test_the_manifest_names_the_connector() -> None:
    installed = connector_registry.get("janusgraph")
    assert installed.manifest.title == "JanusGraph"
    assert JanusGraphConnector.manifest is installed.manifest


def test_the_server_answers() -> None:
    async def run() -> bool:
        connector = JanusGraphConnector.from_values({"url": URL})
        await connector.open()
        try:
            return (await connector.check()).ok
        finally:
            await connector.close()

    assert asyncio.run(run())
