"""Fix values and Add by hand: typed rows checked against the stored records, written, stamped and undone.

Runs against ``neo4j-test``, ``s3-test`` and ``postgres-test``, on the ``Air`` model of ``test_loads``.
"""

from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from invana.backend.access.roles import Role
from invana.backend.graphdata.check import HandRow
from invana.backend.graphdata.errors import HandNodeOnly
from invana.backend.graphdata.hand import add_records, fix_records
from invana.backend.graphdata.loads import How, Load, LoadRefusal, LoadState
from invana.backend.graphdata.run import Acting, preview_load, run_load, wait_load
from invana.backend.graphdata.undo import undo_load
from invana.backend.graphs.graphs import get_graph
from tests.api.test_connections import _bearer
from tests.api.test_storage import _principal, bucket  # noqa: F401 - the fixture
from tests.backend.graphdata.test_loads import AIRPORTS, _acting, _file, _loaded, _model, air  # noqa: F401
from tests.backend.graphdata.test_undo import _airports, _outside
from tests.conftest import Account


async def _typed(acting: Acting, write: Callable[..., Any], type_: str, rows: list[HandRow]) -> tuple[Load, set[str]]:
    """Make, preview, run and settle a fix or an add; the load and its refusal codes."""
    graph = await get_graph(acting.session, "air")
    load = await write(acting, graph, model="Air", type=type_, rows=rows, note="From the AIP")
    await preview_load(acting, load)
    await run_load(acting, load)
    load = await wait_load(acting, load)
    codes = set(await acting.session.scalars(select(LoadRefusal.code).where(LoadRefusal.load_id == load.id)))
    return load, codes


async def _undone(acting: Acting, load_id: Any) -> Load:
    load = await acting.session.get(Load, load_id)
    assert load is not None
    return await wait_load(acting, await undo_load(acting, load))


@pytest.mark.usefixtures("bucket", "air")
def test_a_fix_writes_and_clears_values_refuses_stale_and_missing_rows_and_is_undone(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    admin_account, modeller = add_user("grace", role=Role.ADMIN), add_user("sam", role=Role.MODELLER)
    _model(client, _bearer(client, admin_account))
    act = _acting(client, _principal(client, modeller, Role.MODELLER))
    act(lambda a: _loaded(a, "Airport", **_file("airports.csv", AIRPORTS)))  # BER Berlin 2, CDG Paris 4
    client.portal.call(_outside, "CDG", {"runways": 9})  # type: ignore[union-attr]

    rows = [
        HandRow(key="BER", values={"runways": "5", "name": None}, seen={"runways": 2, "name": "Berlin"}),
        HandRow(key="CDG", values={"runways": 1}, seen={"runways": 4}),  # 9 since it was shown
        HandRow(key="ZZZ", values={"runways": 1}),
    ]
    fixed, codes = act(lambda a: _typed(a, fix_records, "Airport", rows))
    after = client.portal.call(_airports)  # type: ignore[union-attr]
    undo = act(lambda a: _undone(a, fixed.id))
    back = client.portal.call(_airports)  # type: ignore[union-attr]

    assert (fixed.how, fixed.state, fixed.updated, fixed.values_changed, fixed.refused) == (
        How.FIX,
        LoadState.PARTLY,
        1,
        2,
        2,
    )
    assert (fixed.source, fixed.note) == ("Fixed by hand · 3 records", "From the AIP")
    assert codes == {"value.changed_since", "row.no_record"}
    assert after["BER"]["runways"] == 5 and "name" not in after["BER"]
    assert after["BER"]["_inv_source"] == "Fixed by hand" and after["CDG"]["runways"] == 9
    assert undo.state is LoadState.WRITTEN and undo.restored == 2  # runways and name
    assert (back["BER"]["runways"], back["BER"]["name"]) == (2, "Berlin")


@pytest.mark.usefixtures("bucket", "air")
def test_an_add_creates_new_records_refuses_a_held_key_and_never_an_edge_type(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    admin_account, modeller = add_user("grace", role=Role.ADMIN), add_user("sam", role=Role.MODELLER)
    admin = _bearer(client, admin_account)
    _model(client, admin)
    act = _acting(client, _principal(client, modeller, Role.MODELLER))
    act(lambda a: _loaded(a, "Airport", **_file("airports.csv", AIRPORTS)))

    rows = [HandRow(key="MUC", values={"name": "Munich", "runways": 2}), HandRow(key="BER", values={"name": "B"})]
    added, codes = act(lambda a: _typed(a, add_records, "Airport", rows))
    stored = client.portal.call(_airports)  # type: ignore[union-attr]
    with pytest.raises(HandNodeOnly):
        act(lambda a: _typed(a, add_records, "In", [HandRow(key="BER")]))
    edge = client.post(
        "/api/graphs/air/models/Air/types/In/records/add", json={"rows": [{"key": "BER"}]}, headers=admin
    )
    unknown = client.post(
        "/api/graphs/air/models/Air/types/Airport/records/fix",
        json={"rows": [{"key": "BER", "values": {"gates": 3}}]},
        headers=admin,
    )

    assert (added.how, added.state, added.created, added.refused, codes) == (
        How.ADD,
        LoadState.PARTLY,
        1,
        1,
        {"row.key_held"},
    )
    assert stored["MUC"]["name"] == "Munich" and stored["BER"]["name"] == "Berlin"
    assert stored["MUC"]["_inv_source"] == "Added by hand"
    assert (edge.status_code, edge.json()["code"]) == (422, "load.hand_node_only")
    assert (unknown.status_code, unknown.json()["code"]) == (422, "load.mapping_invalid")
