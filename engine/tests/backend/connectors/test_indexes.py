"""Graph connectors list, create and drop indexes and uniqueness constraints in real databases,
count what a uniqueness constraint or a value rule would meet in the data, and
profile a label's values and the labels a relationship type joins.

Runs against the compose ``test`` profile: Neo4j, Memgraph, JanusGraph and ArcadeDB
manage indexes; TinkerGraph refuses, and counts like the rest. Each test loads a
few ``IxPlace`` nodes, and removes them and every index it made afterwards.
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
from invana.backend.connectors.sources.graph.base import (
    Duplicates,
    IndexChange,
    IndexInfo,
    IndexKind,
    Join,
    ValueProfile,
    ValueRule,
)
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
COUNTING = {**CONFIGS, "tinkergraph": {"url": os.environ.get("INVANA_TEST_GREMLIN_URL", "ws://localhost:8183/gremlin")}}

UNIQUE_CODE = IndexInfo(label=LABEL, keys=("code",), kind=IndexKind.UNIQUE)
RANGE_CITY = IndexInfo(label=LABEL, keys=("city",), kind=IndexKind.RANGE)
RANGE_NAME = IndexInfo(label=LABEL, keys=("name",), kind=IndexKind.RANGE)


def _load(kind: str, codes: list[str]) -> None:
    """Replace every ``IxPlace`` with one node per code."""
    _load_rows(kind, [{"code": c, "city": f"city-{i}", "name": f"place-{i}"} for i, c in enumerate(codes)])


def _load_rows(kind: str, rows: list[dict[str, Any]]) -> None:
    """Replace every ``IxPlace`` with one node per row; a key a row leaves out is not set."""
    config = COUNTING[kind]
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
            vertex = g.add_v(LABEL)
            for key, value in row.items():
                vertex = vertex.property(key, value)
            vertex.id_().next()
    finally:
        connection.close()


def _connector(kind: str) -> Any:
    return connector_registry.get(kind).connector().from_values(COUNTING[kind])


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


PLACES = [
    {"code": "LHR", "runways": 2, "size": "large"},
    {"code": "LHR", "runways": 4, "size": "large"},
    {"code": "DXB", "runways": 2, "size": "huge"},
    {"runways": 1, "size": "small"},
]


@pytest.fixture(params=list(COUNTING))
def places(request: pytest.FixtureRequest) -> Iterator[str]:
    _load_rows(request.param, PLACES)
    yield request.param
    _load_rows(request.param, [])


def _counts(kind: str, *reads: Any) -> list[Any]:
    async def run() -> list[Any]:
        connector = _connector(kind)
        try:
            return [await read(connector) for read in reads]
        finally:
            await connector.close()

    return asyncio.run(run())


def test_repeats_and_rule_breaks_are_counted(places: str) -> None:
    counts = _counts(
        places,
        lambda c: c.duplicates(LABEL, ("code",)),
        lambda c: c.violations(LABEL, "code", ValueRule(kind="missing")),
        lambda c: c.violations(LABEL, "runways", ValueRule(kind="below", bound=2)),
        lambda c: c.violations(LABEL, "runways", ValueRule(kind="above", bound=3)),
        lambda c: c.violations(LABEL, "size", ValueRule(kind="outside", values=["large", "small"])),
    )

    assert counts == [Duplicates(values=1, nodes=2), 1, 1, 1, 1]


def test_data_that_keeps_the_rules_counts_nothing(places: str) -> None:
    counts = _counts(
        places,
        lambda c: c.duplicates(LABEL, ("code", "runways")),  # LHR holds two runway counts
        lambda c: c.violations(LABEL, "runways", ValueRule(kind="below", bound=1)),
        lambda c: c.violations(LABEL, "size", ValueRule(kind="outside", values=["large", "huge", "small"])),
    )

    assert counts == [Duplicates(values=0, nodes=0), 0, 0]


def _link(kind: str, source: str, target: str) -> None:
    """Join the places coded ``source`` and ``target`` with an ``IX_ROUTE``."""
    config = COUNTING[kind]
    if "uri" in config:
        auth = (config.get("username", "neo4j"), config["password"])
        with GraphDatabase.driver(config["uri"], auth=auth) as driver, driver.session() as session:
            session.run(
                f"MATCH (a:{LABEL} {{code: $s}}), (b:{LABEL} {{code: $t}}) CREATE (a)-[:IX_ROUTE]->(b)",
                s=source,
                t=target,
            ).consume()
        return
    connection = DriverRemoteConnection(
        config["url"], "g", username=config.get("username", ""), password=config.get("password", "")
    )
    try:
        g = traversal().with_(connection)
        g.V().has(LABEL, "code", source).as_("a").V().has(LABEL, "code", target).add_e("IX_ROUTE").from_("a").constant(
            1
        ).next()  # an edge id may not be readable (JanusGraph)
    finally:
        connection.close()


def test_values_are_profiled_and_joins_listed(places: str) -> None:
    _link(places, "DXB", "DXB")
    profiles, joins = _counts(
        places,
        lambda c: c.profile(LABEL, ("code", "runways", "absent")),
        lambda c: c.joins(["IX_ROUTE"]),
    )
    (codes,) = _counts(places, lambda c: c.distinct_values(LABEL, "code"))

    assert profiles == [
        ValueProfile(key="code", types={"string": 3}, distinct=2, empty=1, sampled=4),
        ValueProfile(key="runways", types={"int": 4}, distinct=3, empty=0, sampled=4),
        ValueProfile(key="absent", types={}, distinct=0, empty=4, sampled=4),
    ]
    assert joins == [Join(type="IX_ROUTE", source=LABEL, target=LABEL)]
    assert sorted(codes) == ["DXB", "LHR"]
