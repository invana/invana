"""The TinkerGraph connector registers itself and answers from a real Gremlin Server.

Runs against the compose ``gremlin-test`` service (``docker compose --profile test up -d``).
"""

import asyncio
import os

from invana.backend.connectors.registry import connector_registry

from invana_tinkergraph import TinkerGraphConnector

URL = os.environ.get("INVANA_TEST_GREMLIN_URL", "ws://localhost:8183/gremlin")


def test_installing_the_package_registers_the_kind() -> None:
    assert connector_registry.get("tinkergraph") is TinkerGraphConnector


def test_the_server_answers() -> None:
    async def run() -> bool:
        connector = TinkerGraphConnector.from_values({"url": URL})
        await connector.open()
        try:
            return (await connector.check()).ok
        finally:
            await connector.close()

    assert asyncio.run(run())
