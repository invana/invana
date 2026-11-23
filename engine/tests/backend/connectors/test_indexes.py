"""Graph connectors list, create and drop indexes and uniqueness constraints in real databases.

Runs against the compose ``test`` profile: Neo4j, Memgraph, JanusGraph and ArcadeDB
manage indexes; TinkerGraph refuses. Each test loads a few ``IxPlace`` nodes,
and removes them and every index it made afterwards.
"""

import asyncio
import os
from collections.abc import Iterator
from typing import Any

import pytest
from gremlin_python.driver.driver_remote_connection import DriverRemoteConnection
from gremlin_python.process.anonymous_traversal import traversal
from neo4j import GraphDatabase

from invana.backend.connectors.registry import connector_registry
from invana.backend.connectors.sources.graph.base import IndexChange, IndexInfo, IndexKind
from invana.backend.core.errors import ValidationFailed

LABEL = "IxPlace"
CONFIGS: dict[str, dict[str, Any]] = {
    "neo4j": {"uri": os.environ.get("INVANA_TEST_NEO4J_URI", "bolt://localhost:7688"), "password": "testpassword"},
    "memgraph": {
        "uri": os.environ.get("INVANA_TEST_MEMGRAPH_URI", "bolt://localhost:7689"),
        "username": "",
        "password": "",
    },
    "janusgraph": {"url": os.environ.get("INVANA_TEST_JANUSGRAPH_URL", "ws://localhost:8185/gremlin")},
    "arcadedb": {
        "url": os.environ.get("INVANA_TEST_ARCADEDB_URL", "ws://localhost:8184/gremlin"),
        "http_url": os.environ.get("INVANA_TEST_ARCADEDB_HTTP_URL", "http://localhost:2481"),
        "username": "root",
        "password": "testpassword",
    },
}
KINDS = list(CONFIGS)

UNIQUE_CODE = IndexInfo(label=LABEL, keys=("code",), kind=IndexKind.UNIQUE)
RANGE_CITY = IndexInfo(label=LABEL, keys=("city",), kind=IndexKind.RANGE)
RANGE_NAME = IndexInfo(label=LABEL, keys=("name",), kind=IndexKind.RANGE)


def _load(kind: str, codes: list[str]) -> None:
    """Replace every ``IxPlace`` with one node per code."""
    config = CONFIGS[kind]
    rows = [{"code": c, "city": f"city-{i}", "name": f"place-{i}"} for i, c in enumerate(codes)]
    if "uri" in config:
        auth = (config.get("username", "neo4j"), config["password"])
        with GraphDatabase.driver(config["uri"], auth=auth) as driver, driver.session() as session:
            session.run(f"MATCH (n:{LABEL}) DETACH DELETE n").consume()
            session.run(f"UNWIND $rows AS r CREATE (n:{LABEL}) SET n = r", rows=rows).consume()
        return
    connection = DriverRemoteConnection(
        config["url"], "g", username=config.get("username", ""), password=config.get("password", "")
    )
    try:
        g = traversal().with_(connection)
        g.V().has_label(LABEL).drop().to_list()
        for row in rows:
            g.add_v(LABEL).property("code", row["code"]).property("city", row["city"]).property(
                "name", row["name"]
            ).id_().next()
    finally:
        connection.close()


def _connector(kind: str) -> Any:
    return connector_registry.get(kind).connector().from_values(CONFIGS[kind])


def _ours(indexes: list[IndexInfo]) -> set[tuple[str, tuple[str, ...], IndexKind]]:
    return {i.target for i in indexes if i.label == LABEL}


async def _drop_all(connector: Any) -> None:
    mine = [i for i in await connector.indexes() if i.label == LABEL]
    await connector.apply_index_changes([IndexChange(action="drop", index=i) for i in mine])


@pytest.fixture(params=KINDS)
def kind(request: pytest.FixtureRequest) -> Iterator[str]:
    yield request.param

    async def clean() -> None:
        connector = _connector(request.param)
        try:
            await _drop_all(connector)
        finally:
            await connector.close()

    asyncio.run(clean())
    _load(request.param, [])


def test_indexes_are_created_listed_and_dropped(kind: str) -> None:
    _load(kind, ["LHR", "DXB", "BOM"])

    async def run() -> tuple[Any, Any, Any]:
        connector = _connector(kind)
        try:
            created = await connector.apply_index_changes(
                [IndexChange(action="create", index=UNIQUE_CODE), IndexChange(action="create", index=RANGE_CITY)]
            )
            listed = _ours(await connector.indexes())
            await _drop_all(connector)
            return created, listed, _ours(await connector.indexes())
        finally:
            await connector.close()

    created, listed, after = asyncio.run(run())
    assert created.failed is None and len(created.applied) == 2
    assert listed == {UNIQUE_CODE.target, RANGE_CITY.target}
    assert after == set()


def test_a_unique_index_over_repeating_values_stops_the_changes(kind: str) -> None:
    _load(kind, ["LHR", "LHR", "DXB"])

    async def run() -> tuple[Any, Any]:
        connector = _connector(kind)
        try:
            result = await connector.apply_index_changes(
                [
                    IndexChange(action="create", index=RANGE_CITY),
                    IndexChange(action="create", index=UNIQUE_CODE),
                    IndexChange(action="create", index=RANGE_NAME),
                ]
            )
            return result, _ours(await connector.indexes())
        finally:
            await connector.close()

    result, listed = asyncio.run(run())
    assert [c.index for c in result.applied] == [RANGE_CITY]
    assert result.failed is not None and result.failed.index == UNIQUE_CODE and result.error
    assert listed == {RANGE_CITY.target}


def test_tinkergraph_does_not_manage_indexes() -> None:
    config = {"url": os.environ.get("INVANA_TEST_GREMLIN_URL", "ws://localhost:8183/gremlin")}
    connector = connector_registry.get("tinkergraph").connector().from_values(config)

    async def run() -> None:
        try:
            with pytest.raises(ValidationFailed, match="does not manage indexes"):
                await connector.indexes()
        finally:
            await connector.close()

    asyncio.run(run())
