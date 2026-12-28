"""Graph connectors read and write a model's records by their key, alike on all five databases.

Runs against the compose ``test`` profile (Neo4j, Memgraph, JanusGraph, ArcadeDB, TinkerGraph). Each test writes
``RcAirport`` and ``RcCountry`` nodes joined by ``RC_IN`` edges through the connector, and deletes them afterwards.
"""

import asyncio
from collections.abc import Iterator
from typing import Any

import pytest

from invana.backend.connectors.registry import connector_registry
from invana.backend.connectors.sources.graph.base import (
    Deleted,
    EdgeCount,
    EdgeRow,
    End,
    NodeUpdate,
    Scope,
    ScopeRule,
    Search,
)
from tests.backend.connectors.test_indexes import COUNTING

AIRPORT, COUNTRY, IN = End(label="RcAirport", key="code"), End(label="RcCountry", key="iso"), "RC_IN"
AIRPORTS = [
    {"code": "BER", "city": "Berlin", "country": "DE", "runways": 2},
    {"code": "MUC", "city": "Munich", "country": "DE", "runways": 2},
    {"code": "TXL", "city": "Berlin", "country": "DE", "runways": 0},
    {"code": "CDG", "city": "Paris", "country": "FR", "runways": 4},
]


def _connector(kind: str) -> Any:
    return connector_registry.get(kind).connector().from_values(COUNTING[kind])


async def _wipe(connector: Any) -> None:
    for end in (AIRPORT, COUNTRY):
        keys = [n.properties[end.key] for n in await connector.list_records(end.label, end.key, limit=200)]
        await connector.delete_nodes(end.label, end.key, keys)


@pytest.fixture(params=list(COUNTING))
def kind(request: pytest.FixtureRequest) -> Iterator[str]:
    yield request.param

    async def clean() -> None:
        connector = _connector(request.param)
        try:
            await _wipe(connector)
        finally:
            await connector.close()

    asyncio.run(clean())


def _codes(nodes: list[Any]) -> list[str]:
    return [n.properties["code"] for n in nodes]


def test_records_are_created_read_in_key_order_updated_and_deleted_alike(kind: str) -> None:
    async def run() -> dict[str, Any]:
        graph = _connector(kind)
        try:
            await _wipe(graph)
            seen: dict[str, Any] = {
                "created": await graph.create_nodes(AIRPORT.label, AIRPORTS)
                + await graph.create_nodes(COUNTRY.label, [{"iso": "DE"}, {"iso": "FR"}]),
                "edges_left": await graph.create_edges(
                    IN,
                    AIRPORT,
                    COUNTRY,
                    [EdgeRow(source=a["code"], target=a["country"], values={"since": 1990}) for a in AIRPORTS],
                ),
            }
            seen["first"] = _codes(await graph.list_records(AIRPORT.label, "code", limit=2))
            seen["next"] = _codes(await graph.list_records(AIRPORT.label, "code", after="CDG", limit=2))
            seen["before"] = _codes(await graph.list_records(AIRPORT.label, "code", before="TXL", limit=2))
            seen["german"] = _codes(await graph.list_records(AIRPORT.label, "code", {"country": "DE"}))
            seen["count"] = await graph.count_records(AIRPORT.label, "code", {"city": "Berlin"})
            berlin = Search(keys=["code", "city"], text="erl")
            seen["found"] = _codes(await graph.list_records(AIRPORT.label, "code", search=berlin))
            seen["found_count"] = await graph.count_records(AIRPORT.label, "code", search=berlin)
            seen["case"] = await graph.count_records(AIRPORT.label, "code", search=Search(keys=["city"], text="ERL"))
            seen["edges"] = await graph.edge_counts(COUNTRY.label, "iso", "DE")
            seen["on"] = await graph.count_edges(AIRPORT.label, "code", ["BER", "MUC", "NOPE"])
            no_edges = Scope(nodes=[ScopeRule(name=AIRPORT.label), ScopeRule(name=COUNTRY.label)], edges=[])
            seen["typed"] = await graph.count_edge_type(IN, AIRPORT.label, COUNTRY.label)
            seen["typed_scoped"] = await graph.count_edge_type(IN, AIRPORT.label, COUNTRY.label, scope=no_edges)
            seen["into_de"] = await graph.edges_on(IN, AIRPORT, COUNTRY, ["DE"], "target")
            seen["from_ber"] = await graph.edges_on(IN, AIRPORT, COUNTRY, ["BER", "NOPE"], "source")

            await graph.update_nodes(AIRPORT.label, "code", [NodeUpdate(key="TXL", set={"runways": 2}, unset=["city"])])
            await graph.update_edges(IN, AIRPORT, COUNTRY, [EdgeRow(source="BER", target="DE", set={"since": 2020})])
            seen["held"] = await graph.values_by_keys(AIRPORT.label, "code", ["TXL", "NOPE"])
            seen["joined"] = await graph.edges_by_ends(IN, AIRPORT, COUNTRY, [("BER", "DE"), ("BER", "FR")])
            seen["edge_gone"] = await graph.delete_edges(IN, AIRPORT, COUNTRY, [EdgeRow(source="CDG", target="FR")])
            seen["nodes_gone"] = await graph.delete_nodes(COUNTRY.label, "iso", ["DE"])
            seen["left"] = await graph.count_records(AIRPORT.label, "code") + await graph.count_records(
                COUNTRY.label, "iso"
            )
            return seen
        finally:
            await graph.close()

    seen = asyncio.run(run())

    assert seen["created"] == 6 and seen["edges_left"] == []
    assert seen["first"] == ["BER", "CDG"] and seen["next"] == ["MUC", "TXL"] and seen["before"] == ["CDG", "MUC"]
    assert seen["german"] == ["BER", "MUC", "TXL"] and seen["count"] == 2
    assert seen["found"] == ["BER", "TXL"] and seen["found_count"] == 2 and seen["case"] == 0
    assert seen["edges"] == [EdgeCount(type=IN, direction="in", other=AIRPORT.label, count=3)]
    assert seen["on"] == 2
    assert seen["typed"] == 4 and seen["typed_scoped"] == 0
    assert [(e.source, e.target, e.values) for e in seen["into_de"]] == [
        ("BER", "DE", {"since": 1990}),
        ("MUC", "DE", {"since": 1990}),
        ("TXL", "DE", {"since": 1990}),
    ]
    assert [(e.source, e.target) for e in seen["from_ber"]] == [("BER", "DE")]
    assert list(seen["held"]) == ["TXL"] and seen["held"]["TXL"]["runways"] == 2
    assert "city" not in seen["held"]["TXL"]
    assert seen["joined"] == {("BER", "DE"): [{"since": 2020}]}
    assert seen["edge_gone"] == Deleted(nodes=0, edges=1)
    assert seen["nodes_gone"] == Deleted(nodes=1, edges=3)  # DE, with its three RC_IN edges
    assert seen["left"] == 5


def test_each_of_several_edges_between_two_nodes_is_read_and_a_stamp_names_one(kind: str) -> None:
    def edge(n: int, **more: Any) -> EdgeRow:
        return EdgeRow(source="BER", target="DE", stamped=("l", n), **more)

    async def run() -> tuple[Any, ...]:
        graph = _connector(kind)
        try:
            await _wipe(graph)
            await graph.create_nodes(AIRPORT.label, AIRPORTS[:1])
            await graph.create_nodes(COUNTRY.label, [{"iso": "DE"}])
            stamps = [{"since": 1990}, *({"since": 1991, "_inv_load_id": "l", "_inv_row": n} for n in (1, 2))]
            made = [EdgeRow(source="BER", target="DE", values=values) for values in stamps]
            await graph.create_edges(IN, AIRPORT, COUNTRY, made)
            left = await graph.update_edges(IN, AIRPORT, COUNTRY, [edge(2, set={"since": 1992})])
            held = await graph.edges_by_ends(IN, AIRPORT, COUNTRY, [("BER", "DE"), ("BER", "DE")])
            gone = await graph.delete_edges(IN, AIRPORT, COUNTRY, [edge(1), edge(2)])
            return left, held, gone, await graph.edges_by_ends(IN, AIRPORT, COUNTRY, [("BER", "DE")])
        finally:
            await graph.close()

    left, held, gone, after = asyncio.run(run())

    assert left == [] and sorted(e["since"] for e in held[("BER", "DE")]) == [1990, 1991, 1992]
    assert gone == Deleted(nodes=0, edges=2) and after == {("BER", "DE"): [{"since": 1990}]}


def test_missing_records_and_ends_are_returned_never_written_and_a_scope_hides_a_label(kind: str) -> None:
    async def run() -> dict[str, Any]:
        graph = _connector(kind)
        try:
            await _wipe(graph)
            await graph.create_nodes(AIRPORT.label, AIRPORTS[:1])
            stray = EdgeRow(source="BER", target="XX")
            outside = Scope(nodes=[ScopeRule(name=COUNTRY.label)], edges=[])
            return {
                "not_found": await graph.update_nodes(AIRPORT.label, "code", [NodeUpdate(key="NOPE", set={"a": 1})]),
                "no_end": await graph.create_edges(IN, AIRPORT, COUNTRY, [stray]),
                "no_edge": await graph.update_edges(IN, AIRPORT, COUNTRY, [stray]),
                "edges": await graph.edge_counts(AIRPORT.label, "code", "BER"),
                "scoped": await graph.list_records(AIRPORT.label, "code", scope=outside),
                "scoped_count": await graph.count_records(AIRPORT.label, "code", scope=outside),
                "count": await graph.count_records(AIRPORT.label, "code"),
            }
        finally:
            await graph.close()

    seen = asyncio.run(run())

    assert seen["not_found"] == ["NOPE"]
    assert seen["no_end"] == [EdgeRow(source="BER", target="XX")] and seen["no_edge"] == seen["no_end"]
    assert seen["edges"] == []
    assert seen["scoped"] == [] and seen["scoped_count"] == 0 and seen["count"] == 1


ANCHORED_AIRPORTS = [
    {"code": "BER", "city": "Berlin"},
    {"code": "TXL", "city": "BERLIN"},
    {"code": "MUC", "city": "munich"},
    {"code": "JFK", "city": 7},
    {"code": "CDG"},
]
CAPITALS = [
    {"iso": "DE", "capital": "Berlin"},
    {"iso": "FR", "capital": "Paris"},
    {"iso": "XX", "capital": 7},
    {"iso": "YY", "capital": "MUNICH"},
    {"iso": "ZZ"},
]


def test_anchor_matches_are_the_from_nodes_whose_value_the_to_side_holds(kind: str) -> None:
    async def run() -> tuple[int, int]:
        graph = _connector(kind)
        try:
            await _wipe(graph)
            await graph.create_nodes(AIRPORT.label, ANCHORED_AIRPORTS)
            await graph.create_nodes(COUNTRY.label, CAPITALS)
            exact = await graph.count_anchor_matches(AIRPORT.label, "city", COUNTRY.label, "capital")
            folded = await graph.count_anchor_matches(
                AIRPORT.label, "city", COUNTRY.label, "capital", case_insensitive=True
            )
            return exact, folded
        finally:
            await graph.close()

    # exact: Berlin and 7; folded adds BERLIN and munich; CDG and ZZ hold no value and match nothing
    assert asyncio.run(run()) == (2, 4)


def test_anchor_matches_are_zero_when_no_value_is_held_on_both_sides(kind: str) -> None:
    async def run() -> tuple[int, int]:
        graph = _connector(kind)
        try:
            await _wipe(graph)
            await graph.create_nodes(AIRPORT.label, ANCHORED_AIRPORTS)
            await graph.create_nodes(COUNTRY.label, CAPITALS)
            exact = await graph.count_anchor_matches(AIRPORT.label, "code", COUNTRY.label, "iso")
            folded = await graph.count_anchor_matches(
                AIRPORT.label, "code", COUNTRY.label, "iso", case_insensitive=True
            )
            return exact, folded
        finally:
            await graph.close()

    assert asyncio.run(run()) == (0, 0)
