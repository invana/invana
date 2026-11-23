"""The TinkerGraph connector is read from its manifest and answers from a real Gremlin Server.

Runs against the compose ``gremlin-test`` service (``docker compose --profile test up -d``).
"""

import asyncio
import os

from invana.backend.connectors.registry import connector_registry

URL = os.environ.get("INVANA_TEST_GREMLIN_URL", "ws://localhost:8183/gremlin")


TinkerGraphConnector = connector_registry.get("tinkergraph").connector()


def test_the_manifest_names_the_connector() -> None:
    installed = connector_registry.get("tinkergraph")
    assert installed.manifest.title == "TinkerGraph"
    assert (
        TinkerGraphConnector.__name__ == "TinkerGraphConnector" and TinkerGraphConnector.manifest is installed.manifest
    )


def test_the_server_answers() -> None:
    async def run() -> bool:
        connector = TinkerGraphConnector.from_values({"url": URL})
        await connector.open()
        try:
            return (await connector.check()).ok
        finally:
            await connector.close()

    assert asyncio.run(run())
