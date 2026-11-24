"""Loads: a file and a dataset written into a model's node and edge types, checked, stamped and logged.

Runs against ``neo4j-test``, ``s3-test`` and ``postgres-test`` from the compose ``test`` profile. Each test builds the
``Air`` model (``LdAirport`` and ``LdCountry`` joined by ``LD_IN``) through the API, picks a fresh bucket as storage,
and wipes those labels, and the constraints publishing made on them, before and after.
Loads run on the app's own loop (``client.portal``), as the person acting.
"""

import asyncio
from collections.abc import AsyncIterator, Callable, Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from invana.backend.access.identity.models import Principal
from invana.backend.access.roles import Role
from invana.backend.connectors.registry import connector_registry
from invana.backend.connectors.sources.graph.base import End
from invana.backend.core.errors import PermissionDenied
from invana.backend.graphdata.check import Mapping
from invana.backend.graphdata.errors import LoadBusy, NotDraft, TooLarge, Unreadable, VersionChanged
from invana.backend.graphdata.loads import Load, LoadChange, LoadRecord, LoadRefusal, LoadState
from invana.backend.graphdata.run import (
    Acting,
    create_load,
    map_load,
    preview_load,
    run_load,
    sweep_interrupted,
    wait_load,
)
from invana.backend.graphs.graphs import get_graph
from tests.api.test_connections import NEO4J, _bearer
from tests.api.test_datasets import DATABASE
from tests.api.test_datasets import _run as _sql
from tests.api.test_files import STORE
from tests.api.test_storage import BUCKET, _principal, bucket  # noqa: F401 - the fixture
from tests.conftest import Account

AIRPORTS = b"code,name,runways,lat,lon\nBER,Berlin,2,52.36,13.5\nCDG,Paris,4,49.0,2.55\nXXX,Nowhere,two,,\n"
AIRPORTS_AGAIN = (
    b"code,name,runways,lat,lon\nBER,Berlin,3,52.36,13.5\nCDG,Paris,4,49.0,2.55\nMUC,Munich,2,48.35,11.79\n"
)
COUNTRIES = b"iso\nDE\nFR\n"
ROUTES = """
DROP TABLE IF EXISTS public.airport_in;
CREATE TABLE public.airport_in ("from" text, "to" text, since integer);
INSERT INTO public.airport_in VALUES ('BER', 'DE', 1990), ('CDG', 'FR', 1974), ('BER', 'XX', 2000);
"""


async def _wipe() -> None:
    graph = connector_registry.get("neo4j").connector().from_values(NEO4J)
    try:
        await graph.write("MATCH (n) WHERE n:LdAirport OR n:LdCountry OR n:Region DETACH DELETE n")
        for found in await graph.run("SHOW CONSTRAINTS YIELD name, labelsOrTypes RETURN name, labelsOrTypes"):
            if set(found["labelsOrTypes"]) & {"LdAirport", "LdCountry", "Region"}:  # publishing made them
                await graph.write(f"DROP CONSTRAINT {found['name']} IF EXISTS")
    finally:
        await graph.close()


@pytest.fixture
def air() -> Iterator[None]:
    asyncio.run(_wipe())
    _sql(ROUTES)
    yield
    asyncio.run(_wipe())
    _sql("DROP TABLE IF EXISTS public.airport_in;")


def _model(client: TestClient, admin: dict[str, str]) -> str:
    """The ``air`` Graph over neo4j-test, the ``Air`` model published, storage picked, the routes table connected."""
    db = client.post("/api/connections", json={"name": "air-db", "kind": "neo4j", "config": NEO4J}, headers=admin)
    client.post("/api/graphs", json={"name": "air", "connection_id": db.json()["id"]}, headers=admin)
    store = {"name": "storage", "kind": "s3", "config": STORE | {"bucket": BUCKET, "prefix": "invana"}}
    client.put(
        "/api/storage",
        json={"connection_id": client.post("/api/connections", json=store, headers=admin).json()["id"]},
        headers=admin,
    )
    source = {"name": "routes", "kind": "postgres", "config": DATABASE}
    assert client.post("/api/connections", json=source, headers=admin).status_code == 201
    graph = "/api/graphs/air/models"
    client.post(graph, json={"name": "Air"}, headers=admin)
    airport = [
        {"name": "code", "key": True},
        {"name": "name"},
        {"name": "runways", "range": "int"},
        {"name": "location", "range": "point"},
    ]
    client.post(
        f"{graph}/Air/draft/node-types",
        json={"name": "Airport", "label": "LdAirport", "properties": airport},
        headers=admin,
    )
    client.post(
        f"{graph}/Air/draft/node-types",
        json={"name": "Country", "label": "LdCountry", "properties": [{"name": "iso", "key": True}]},
        headers=admin,
    )
    edge = {
        "name": "In",
        "type": "LD_IN",
        "source": "Airport",
        "target": "Country",
        "properties": [{"name": "since", "range": "int"}],
    }
    client.post(f"{graph}/Air/draft/edge-types", json=edge, headers=admin)
    published = client.post(f"{graph}/Air/publish", json={}, headers=admin)
    assert published.status_code == 200, published.text
    return db.json()["id"]


def _acting(client: TestClient, principal: Principal, **settings: Any) -> Callable[[Callable[[Acting], Any]], Any]:
    """Run ``act`` with an ``Acting`` for ``principal`` on the app's loop."""
    state = client.app.state  # type: ignore[attr-defined]

    def run(act: Callable[[Acting], Any]) -> Any:
        async def go() -> Any:
            async with state.database.session() as session:
                return await act(
                    Acting(session, state.connector_pool, principal, state.settings.model_copy(update=settings))
                )

        return client.portal.call(go)  # type: ignore[union-attr]

    return run


async def _chunks(data: bytes) -> AsyncIterator[bytes]:
    yield data


def _file(name: str, data: bytes) -> dict[str, Any]:
    return {"file": (name, _chunks(data))}


async def _loaded(acting: Acting, type_: str, **source: Any) -> tuple[Load, Any]:
    """Create, preview, run and wait for one load; the settled load and its preview."""
    graph = await get_graph(acting.session, "air")
    load = await create_load(acting, graph, model="Air", type=type_, **source)
    preview = await preview_load(acting, load)
    await run_load(acting, load)
    return await wait_load(acting, load), preview


def _counts(load: Load) -> tuple[Any, ...]:
    return load.state, load.created, load.updated, load.unchanged, load.values_changed, load.refused


@pytest.mark.usefixtures("bucket", "air")
def test_a_file_and_a_dataset_load_into_node_and_edge_types_and_a_rerun_writes_nothing(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    admin_account, modeller = add_user("grace", role=Role.ADMIN), add_user("sam", role=Role.MODELLER)
    _model(client, _bearer(client, admin_account))
    act = _acting(client, _principal(client, modeller, Role.MODELLER))

    first, first_preview = act(lambda a: _loaded(a, "Airport", **_file("airports.csv", AIRPORTS)))
    countries, _ = act(lambda a: _loaded(a, "Country", **_file("countries.csv", COUNTRIES)))
    second, _ = act(lambda a: _loaded(a, "Airport", **_file("airports.csv", AIRPORTS_AGAIN)))
    third, third_preview = act(lambda a: _loaded(a, "Airport", **_file("airports.csv", AIRPORTS_AGAIN)))
    edges, _ = act(lambda a: _loaded(a, "In", source=("routes", "public.airport_in")))
    edges_again, _ = act(lambda a: _loaded(a, "In", source=("routes", "public.airport_in")))

    async def logged(a: Acting) -> dict[str, Any]:
        graph = connector_registry.get("neo4j").connector().from_values(NEO4J)
        try:
            stored = await graph.values_by_keys("LdAirport", "code", ["BER"])
            joined = await graph.edges_by_ends(
                "LD_IN", End(label="LdAirport", key="code"), End(label="LdCountry", key="iso"), [("BER", "DE")]
            )
        finally:
            await graph.close()
        changes = (await a.session.scalars(select(LoadChange).where(LoadChange.load_id == second.id))).all()
        record = await a.session.scalar(
            select(LoadRecord).where(LoadRecord.load_id == second.id, LoadRecord.record_key == "BER")
        )
        refusals = (
            await a.session.scalars(select(LoadRefusal).where(LoadRefusal.load_id.in_([first.id, edges.id])))
        ).all()
        return {"stored": stored["BER"], "joined": joined, "changes": changes, "record": record, "refusals": refusals}

    seen = act(logged)
    ber = seen["stored"]

    assert (first_preview.created, first_preview.refused) == (2, 1)
    assert next(c for c in first_preview.columns if c.column == "runways").refused == {"value.range": 1}
    assert first.mapping["points"] == {"location": ["lat", "lon"]}
    assert _counts(first) == (LoadState.PARTLY, 2, 0, 0, 0, 1)
    assert _counts(countries) == (LoadState.WRITTEN, 2, 0, 0, 0, 0)
    assert _counts(second) == (LoadState.WRITTEN, 1, 1, 1, 1, 0)  # MUC created, BER's runways changed, CDG kept
    assert (third_preview.created, third_preview.updated, third_preview.unchanged) == (0, 0, 3)
    assert _counts(third) == (LoadState.WRITTEN, 0, 0, 3, 0, 0)
    assert _counts(edges) == (LoadState.PARTLY, 2, 0, 0, 0, 1)
    assert _counts(edges_again) == (LoadState.PARTLY, 0, 0, 2, 0, 1)
    assert ber["runways"] == 3 and ber["location"] == {"lat": 52.36, "lon": 13.5}
    assert (ber["_inv_load_id"], ber["_inv_row"], ber["_inv_version"], ber["_inv_source"]) == (
        str(second.id),
        1,
        1,
        "airports.csv",
    )
    assert seen["joined"][("BER", "DE")]["since"] == 1990 and seen["joined"][("BER", "DE")]["_inv_load_id"] == str(
        edges.id
    )
    assert [(c.record_key, c.property, c.before, c.after) for c in seen["changes"] if c.record_key == "BER"] == [
        ("BER", "runways", 2, 3)
    ]
    assert seen["record"].stamp_before["_inv_load_id"] == str(first.id)
    assert {r.code for r in seen["refusals"]} == {"value.range", "edge.no_endpoint"}


@pytest.mark.usefixtures("bucket", "air")
def test_a_load_is_refused_what_it_may_not_write_a_busy_type_a_changed_version_and_a_bad_file(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    admin_account, modeller = add_user("grace", role=Role.ADMIN), add_user("sam", role=Role.MODELLER)
    admin = _bearer(client, admin_account)
    db = _model(client, admin)
    as_admin = _acting(client, _principal(client, admin_account, Role.ADMIN))
    as_modeller = _acting(client, _principal(client, modeller, Role.MODELLER))
    client.patch(f"/api/connections/{db}/tools", json={"access": {"update_records": ["admin"]}}, headers=admin)

    written, _ = as_admin(lambda a: _loaded(a, "Airport", **_file("airports.csv", AIRPORTS)))
    new_only, _ = as_modeller(lambda a: _loaded(a, "Airport", **_file("more.csv", b"code\nAMS\n")))
    with pytest.raises(PermissionDenied, match="Update records"):
        as_modeller(lambda a: _loaded(a, "Airport", **_file("airports.csv", AIRPORTS_AGAIN)))
    with pytest.raises(NotDraft):
        as_admin(lambda a: run_load(a, written))

    async def drafts(a: Acting) -> tuple[Load, Load]:
        graph = await get_graph(a.session, "air")
        one = await create_load(a, graph, model="Air", type="Country", **_file("c1.csv", COUNTRIES))
        two = await create_load(a, graph, model="Air", type="Country", **_file("c2.csv", COUNTRIES))
        one.state = LoadState.RUNNING  # as if another process were writing it
        return one, two

    one, two = as_admin(drafts)

    async def run_two(a: Acting) -> Load:
        load = await a.session.get(Load, two.id)
        assert load is not None
        return await run_load(a, load)

    with pytest.raises(LoadBusy):
        as_admin(run_two)
    swept = as_admin(lambda a: sweep_interrupted(a.session))
    interrupted = as_admin(lambda a: a.session.get(Load, one.id))

    client.post("/api/graphs/air/models/Air/draft", headers=admin)
    client.post(
        "/api/graphs/air/models/Air/draft/node-types",
        json={"name": "Region", "properties": [{"name": "id", "key": True}]},
        headers=admin,
    )
    assert client.post("/api/graphs/air/models/Air/publish", json={}, headers=admin).status_code == 200

    async def remapped(a: Acting) -> Any:
        load = await a.session.get(Load, two.id)
        assert load is not None
        with pytest.raises(VersionChanged):
            await preview_load(a, load)
        await map_load(a, load, Mapping.model_validate(load.mapping))
        return await preview_load(a, load)

    after_remap = as_admin(remapped)
    with pytest.raises(TooLarge):
        _acting(client, _principal(client, admin_account, Role.ADMIN), load_max_bytes=10)(
            lambda a: _loaded(a, "Airport", **_file("airports.csv", AIRPORTS))
        )
    with pytest.raises(Unreadable):
        as_admin(lambda a: _loaded(a, "Airport", **_file("airports.txt", AIRPORTS)))
    with pytest.raises(Unreadable):
        as_admin(lambda a: _loaded(a, "Airport", **_file("airports.json", b"{not json")))

    assert _counts(written) == (LoadState.PARTLY, 2, 0, 0, 0, 1)
    assert _counts(new_only) == (LoadState.WRITTEN, 1, 0, 0, 0, 0)
    assert swept == 1 and (interrupted.state, interrupted.error) == (LoadState.FAILED, "interrupted")
    assert after_remap.created == 2
