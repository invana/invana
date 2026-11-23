"""A source that answers with an error is told apart from one that cannot be reached.

Runs against the compose ``neo4j-test`` and ``gremlin-test`` services.
"""

import asyncio
import os
from typing import Any

import pytest

from invana.backend.connectors.registry import connector_registry
from invana.backend.core.errors import SourceRefused, SourceUnavailable

NEO4J = {"uri": os.environ.get("INVANA_TEST_NEO4J_URI", "bolt://localhost:7688"), "password": "testpassword"}
GREMLIN = {"url": os.environ.get("INVANA_TEST_GREMLIN_URL", "ws://localhost:8183/gremlin")}


@pytest.mark.parametrize(
    ("kind", "config", "unreachable", "refused"),
    [
        ("neo4j", NEO4J, {"uri": "bolt://127.0.0.1:1"}, lambda c: c.run("THIS IS NOT CYPHER")),
        (
            "tinkergraph",
            GREMLIN,
            {"url": "ws://127.0.0.1:1/gremlin"},
            lambda c: c.run(lambda g: g.inject("a").math("_ / 0").to_list()),
        ),
    ],
)
def test_a_refusal_is_not_reported_as_unreachable(
    kind: str, config: dict[str, Any], unreachable: dict[str, str], refused: Any
) -> None:
    connector_class = connector_registry.get(kind).connector()

    async def run() -> None:
        answering = connector_class.from_values(config)
        with pytest.raises(SourceRefused, match="refused the request"):
            await refused(answering)
        await answering.close()

        gone = connector_class.from_values({**config, **unreachable})
        with pytest.raises(SourceUnavailable, match="did not answer"):
            await gone.schema()
        await gone.close()

    asyncio.run(run())
