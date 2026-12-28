"""Merge: records folded into a survivor, their edges moved or dropped, and an undo that makes them again.

Runs against ``neo4j``, ``s3`` and ``postgres``, on the ``Air`` model of ``test_loads``: airports
BER, CDG and SXF, countries DE and FR, ``LD_IN`` edges BER → DE, SXF → DE and SXF → FR.
"""

from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from invana.backend.connectors.registry import connector_registry
from invana.backend.connectors.sources.graph.base import EdgeRow, End
from invana.backend.graphdata.check import HandRow
from invana.backend.graphdata.errors import MergeOtherEdges, MergeSameRecord
from invana.backend.graphdata.hand import add_records
from invana.backend.graphdata.loads import Load, LoadRefusal, LoadState
from invana.backend.graphdata.merge import MergePreview, merge_records, preview_merge, run_merge
from invana.backend.graphdata.run import Acting, preview_load, run_load, wait_load
from invana.backend.graphdata.undo import undo_load
from invana.backend.graphs.graphs import get_graph
from tests.api.test_connections import NEO4J, _bearer
from tests.api.test_storage import _principal, bucket  # noqa: F401 - the fixture
from tests.backend.graphdata.test_loads import AIRPORTS, COUNTRIES, _acting, _file, _loaded, _model, air  # noqa: F401
from tests.conftest import Account

AIRPORT, COUNTRY = End(label="LdAirport", key="code"), End(label="LdCountry", key="iso")
IN_EDGES = b"from,to,since\nBER,DE,1990\nSXF,DE,2000\nSXF,FR,2001\n"
IN_ROWS = b"from,to,since\nBER,DE,1995\nCDG,FR,2000\n"


async def _graph(read: Callable[[Any], Any]) -> Any:
    graph = connector_registry.get("neo4j").connector().from_values(NEO4J)
    try:
        return await read(graph)
    finally:
        await graph.close()


async def _state(graph: Any) -> dict[str, Any]:
    """The airports, and every LD_IN edge leaving them, as (source, target) → its values."""
    nodes = await graph.values_by_keys(AIRPORT.label, "code", ["BER", "CDG", "SXF"])
    edges = await graph.edges_on("LD_IN", AIRPORT, COUNTRY, ["BER", "CDG", "SXF"], "source")
    return {"nodes": nodes, "edges": {(e.source, e.target): e.values for e in edges}}


async def _with_sxf(acting: Acting) -> None:
    """SXF, added by hand."""
    graph = await get_graph(acting.session, "air", acting.principal.user_id)
    sxf = HandRow(key="SXF", values={"name": "Schönefeld", "runways": 0})
    added = await add_records(acting, graph, model="Air", type="Airport", rows=[sxf])
    await preview_load(acting, added)
    await run_load(acting, added)
    await wait_load(acting, added)


async def _merged(acting: Acting, keep: dict[str, Any]) -> tuple[MergePreview, Load]:
    graph = await get_graph(acting.session, "air", acting.principal.user_id)
    load = await merge_records(acting, graph, model="Air", type="Airport", into="BER", from_=["SXF"], keep=keep)
    preview = await preview_merge(acting, load)
    await run_merge(acting, load)
    return preview, await wait_load(acting, load)


async def _undone(acting: Acting, load_id: Any) -> Load:
    load = await acting.session.get(Load, load_id)
    assert load is not None
    return await wait_load(acting, await undo_load(acting, load))


@pytest.mark.usefixtures("bucket", "air")
def test_a_merge_moves_edges_to_the_survivor_drops_one_it_has_and_its_undo_makes_everything_again(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    owner_account = add_user("grace")
    _model(client, _bearer(client, owner_account))
    act = _acting(client, _principal(client, owner_account))
    act(lambda a: _loaded(a, "Airport", **_file("airports.csv", AIRPORTS)))  # BER Berlin 2, CDG Paris 4
    act(lambda a: _loaded(a, "Country", **_file("countries.csv", COUNTRIES)))
    act(_with_sxf)
    act(lambda a: _loaded(a, "In", **_file("in.csv", IN_EDGES)))
    before = client.portal.call(_graph, _state)  # type: ignore[union-attr]

    preview, merged = act(lambda a: _merged(a, {"name": "SXF"}))
    after = client.portal.call(_graph, _state)  # type: ignore[union-attr]
    undo = act(lambda a: _undone(a, merged.id))
    back = client.portal.call(_graph, _state)  # type: ignore[union-attr]

    assert (preview.merged, preview.edges_moved, preview.edges_dropped, preview.other_edges) == (1, 1, 1, [])
    assert [(e.type, e.direction, e.other, e.moved, e.dropped, e.duplicates, e.self_loops) for e in preview.edges] == [
        ("In", "out", "Country", 1, 1, 1, 0)  # SXF → FR moves; SXF → DE is BER's already
    ]
    assert [(v.property, v.value) for v in preview.values if v.changed] == [("name", "Schönefeld")]
    assert (merged.state, merged.merged, merged.edges_moved, merged.edges_dropped) == (LoadState.WRITTEN, 1, 1, 1)
    assert "SXF" not in after["nodes"] and after["nodes"]["BER"]["name"] == "Schönefeld"
    assert set(after["edges"]) == {("BER", "DE"), ("BER", "FR")}
    assert after["edges"][("BER", "FR")]["since"] == 2001
    assert after["edges"][("BER", "FR")]["_inv_source"] == "Merged"
    assert after["edges"][("BER", "DE")]["since"] == 1990  # BER's own, kept

    assert (undo.state, undo.created) == (LoadState.WRITTEN, 3)  # SXF and its two edges
    assert back["nodes"]["SXF"]["name"] == "Schönefeld" and back["nodes"]["BER"]["name"] == "Berlin"
    assert back["nodes"]["BER"]["_inv_load_id"] == before["nodes"]["BER"]["_inv_load_id"]
    assert set(back["edges"]) == set(before["edges"])
    assert back["edges"][("SXF", "FR")]["since"] == 2001


async def _since(graph: Any) -> list[tuple[str, str, int]]:
    """Every LD_IN edge leaving BER, CDG and SXF, one by one, with its since."""
    found = await graph.edges_on("LD_IN", AIRPORT, COUNTRY, ["BER", "CDG", "SXF"], "source")
    return sorted((e.source, e.target, e.values["since"]) for e in found)


def _join(client: TestClient, *edges: tuple[str, str, int]) -> None:
    """LD_IN edges written outside Invana, which makes no second one between two records."""
    rows = [EdgeRow(source=s, target=t, values={"since": since}) for s, t, since in edges]
    client.portal.call(_graph, lambda g: g.create_edges("LD_IN", AIRPORT, COUNTRY, rows))  # type: ignore[union-attr]


@pytest.mark.usefixtures("bucket", "air")
@pytest.mark.parametrize("batch", [1_000, 2])
def test_a_merge_moves_each_of_several_edges_and_its_undo_brings_each_back(
    client: TestClient, add_user: Callable[..., Account], monkeypatch: pytest.MonkeyPatch, batch: int
) -> None:
    owner_account = add_user("grace")
    _model(client, _bearer(client, owner_account))
    act = _acting(client, _principal(client, owner_account))
    act(lambda a: _loaded(a, "Airport", **_file("airports.csv", AIRPORTS)))
    act(lambda a: _loaded(a, "Country", **_file("countries.csv", COUNTRIES)))
    act(_with_sxf)
    # SXF has three to FR, two of them alike, and two to DE, one of them alike to the one BER has
    _join(client, ("SXF", "FR", 2001), ("SXF", "FR", 2001), ("SXF", "FR", 2002), ("SXF", "DE", 1990))
    _join(client, ("SXF", "DE", 1991), ("BER", "DE", 1990))
    before = client.portal.call(_graph, _since)  # type: ignore[union-attr]
    monkeypatch.setattr(client.app.state.settings, "load_batch", batch)  # type: ignore[attr-defined]

    preview, merged = act(lambda a: _merged(a, {}))
    after = client.portal.call(_graph, _since)  # type: ignore[union-attr]
    _join(client, ("BER", "FR", 2002))  # made since, outside Invana: undo leaves it
    undo = act(lambda a: _undone(a, merged.id))
    back = client.portal.call(_graph, _since)  # type: ignore[union-attr]

    assert (preview.edges_moved, preview.edges_dropped) == (4, 1) == (merged.edges_moved, merged.edges_dropped)
    to_de, to_fr = [("BER", "DE", y) for y in (1990, 1991)], [("BER", "FR", y) for y in (2001, 2001, 2002)]
    assert after == to_de + to_fr
    assert (undo.state, undo.removed, undo.created, undo.kept) == (LoadState.WRITTEN, 4, 6, 0)
    assert back == sorted([*before, ("BER", "FR", 2002)])


@pytest.mark.usefixtures("bucket", "air")
def test_a_row_for_one_of_several_edges_is_refused_and_changes_none(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    owner_account = add_user("grace")
    _model(client, _bearer(client, owner_account))
    act = _acting(client, _principal(client, owner_account))
    act(lambda a: _loaded(a, "Airport", **_file("airports.csv", AIRPORTS)))
    act(lambda a: _loaded(a, "Country", **_file("countries.csv", COUNTRIES)))
    _join(client, ("BER", "DE", 1990), ("BER", "DE", 1991))

    async def refused(acting: Acting) -> tuple[Load, list[tuple[int, str]]]:
        load = next(x for x in await _loaded(acting, "In", **_file("in.csv", IN_ROWS)) if isinstance(x, Load))
        found = await acting.session.scalars(select(LoadRefusal).where(LoadRefusal.load_id == load.id))
        return load, [(r.row, r.code) for r in found]

    load, refusals = act(refused)
    held = client.portal.call(_graph, _since)  # type: ignore[union-attr]

    assert (load.state, load.created, load.updated) == (LoadState.PARTLY, 1, 0) and refusals == [(1, "edge.several")]
    assert held == [("BER", "DE", 1990), ("BER", "DE", 1991), ("CDG", "FR", 2000)]


@pytest.mark.usefixtures("bucket", "air")
def test_a_merge_is_refused_edges_the_model_does_not_declare_and_a_record_named_twice(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    owner_account = add_user("grace")
    _model(client, _bearer(client, owner_account))
    act = _acting(client, _principal(client, owner_account))
    act(lambda a: _loaded(a, "Airport", **_file("airports.csv", AIRPORTS)))
    act(_with_sxf)
    near = [EdgeRow(source="SXF", target="CDG")]
    client.portal.call(_graph, lambda g: g.create_edges("LD_NEAR", AIRPORT, AIRPORT, near))  # type: ignore[union-attr]

    async def refused(acting: Acting) -> MergePreview:
        graph = await get_graph(acting.session, "air", acting.principal.user_id)
        load = await merge_records(acting, graph, model="Air", type="Airport", into="BER", from_=["SXF"])
        preview = await preview_merge(acting, load)
        with pytest.raises(MergeOtherEdges, match="LD_NEAR"):
            await run_merge(acting, load)
        with pytest.raises(MergeSameRecord):
            await merge_records(acting, graph, model="Air", type="Airport", into="BER", from_=["BER"])
        return preview

    preview = act(refused)
    still = client.portal.call(_graph, _state)  # type: ignore[union-attr]

    assert [(c.type, c.direction, c.count) for c in preview.other_edges] == [("LD_NEAR", "out", 1)]
    assert "SXF" in still["nodes"]
