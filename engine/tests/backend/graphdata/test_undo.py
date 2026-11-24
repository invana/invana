"""Undo: a load's created records removed with their edges, its changed values put back, what changed since kept.

Runs against ``neo4j-test``, ``s3-test`` and ``postgres-test``, on the ``Air`` model of ``test_loads``.
"""

from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient

from invana.backend.access.roles import Role
from invana.backend.connectors.registry import connector_registry
from invana.backend.connectors.sources.graph.base import NodeUpdate
from invana.backend.core.errors import PermissionDenied
from invana.backend.graphdata.errors import AlreadyUndone, NotUndoable
from invana.backend.graphdata.loads import Load, LoadState
from invana.backend.graphdata.run import Acting, create_load, wait_load
from invana.backend.graphdata.undo import UndoPreview, preview_undo, undo_load
from invana.backend.graphs.graphs import get_graph
from tests.api.test_connections import NEO4J, _bearer
from tests.api.test_storage import _principal, bucket  # noqa: F401 - the fixture
from tests.backend.graphdata.test_loads import (
    AIRPORTS,
    AIRPORTS_AGAIN,
    COUNTRIES,
    _acting,
    _file,
    _loaded,
    _model,
    air,  # noqa: F401 - the fixture
)
from tests.conftest import Account


async def _undone(acting: Acting, load_id: Any) -> tuple[UndoPreview, Load, Load]:
    """Preview and undo the load ``load_id``; the preview, the settled undo, and the load after it."""
    load = await acting.session.get(Load, load_id)
    assert load is not None
    preview = await preview_undo(acting, load)
    undo = await wait_load(acting, await undo_load(acting, load))
    await acting.session.refresh(load)
    return preview, undo, load


async def _airports() -> dict[Any, dict[str, Any]]:
    graph = connector_registry.get("neo4j").connector().from_values(NEO4J)
    try:
        return await graph.values_by_keys("LdAirport", "code", ["BER", "CDG", "MUC"])
    finally:
        await graph.close()


async def _outside(code: str, values: dict[str, Any]) -> None:
    graph = connector_registry.get("neo4j").connector().from_values(NEO4J)
    try:
        await graph.update_nodes("LdAirport", "code", [NodeUpdate(key=code, set=values)])
    finally:
        await graph.close()


def _counts(preview: UndoPreview) -> tuple[int, int, int, int]:
    return preview.removed, preview.edges_removed, preview.restored, preview.kept


@pytest.mark.usefixtures("bucket", "air")
def test_undo_removes_what_a_load_created_restores_what_it_changed_and_keeps_what_changed_since(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    admin_account, modeller = add_user("grace", role=Role.ADMIN), add_user("sam", role=Role.MODELLER)
    _model(client, _bearer(client, admin_account))
    act = _acting(client, _principal(client, modeller, Role.MODELLER))

    first, _ = act(lambda a: _loaded(a, "Airport", **_file("airports.csv", AIRPORTS)))
    act(lambda a: _loaded(a, "Country", **_file("countries.csv", COUNTRIES)))
    act(lambda a: _loaded(a, "In", source=("routes", "public.airport_in")))
    second, _ = act(lambda a: _loaded(a, "Airport", **_file("airports.csv", AIRPORTS_AGAIN)))
    client.portal.call(_outside, "CDG", {"name": "Paris CDG"})  # type: ignore[union-attr]

    second_preview, second_undo, second_after = act(lambda a: _undone(a, second.id))
    between = client.portal.call(_airports)  # type: ignore[union-attr]
    first_preview, first_undo, first_after = act(lambda a: _undone(a, first.id))
    after = client.portal.call(_airports)  # type: ignore[union-attr]

    assert _counts(second_preview) == (1, 0, 1, 0)  # MUC removed; BER's runways put back
    assert (second_undo.state, second_undo.removed, second_undo.restored, second_undo.kept) == (
        LoadState.WRITTEN,
        1,
        1,
        0,
    )
    assert second_undo.undo_of == second.id and second_after.state is LoadState.UNDONE
    assert "MUC" not in between and between["BER"]["runways"] == 2
    assert between["BER"]["_inv_load_id"] == str(first.id)  # the stamp it had before
    assert _counts(first_preview) == (1, 1, 0, 1)  # BER with its LD_IN edge; CDG's name changed since
    assert (first_undo.removed, first_undo.kept, first_after.state) == (1, 1, LoadState.UNDONE)
    assert list(after) == ["CDG"] and after["CDG"]["name"] == "Paris CDG"


@pytest.mark.usefixtures("bucket", "air")
def test_a_load_is_undone_once_a_draft_or_an_undo_never_and_a_role_without_delete_is_refused(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    admin_account, modeller = add_user("grace", role=Role.ADMIN), add_user("sam", role=Role.MODELLER)
    admin = _bearer(client, admin_account)
    db = _model(client, admin)
    as_admin = _acting(client, _principal(client, admin_account, Role.ADMIN))
    as_modeller = _acting(client, _principal(client, modeller, Role.MODELLER))
    client.patch(f"/api/connections/{db}/tools", json={"access": {"delete_records": ["admin"]}}, headers=admin)

    written, _ = as_admin(lambda a: _loaded(a, "Country", **_file("countries.csv", COUNTRIES)))

    async def draft(a: Acting) -> Load:
        graph = await get_graph(a.session, "air")
        return await create_load(a, graph, model="Air", type="Country", **_file("c.csv", COUNTRIES))

    drafted = as_admin(draft)
    with pytest.raises(PermissionDenied, match="Delete records"):
        as_modeller(lambda a: _undone(a, written.id))
    still = as_admin(lambda a: a.session.get(Load, written.id))
    _, undo, _ = as_admin(lambda a: _undone(a, written.id))
    with pytest.raises(AlreadyUndone):
        as_admin(lambda a: _undone(a, written.id))
    with pytest.raises(NotUndoable):
        as_admin(lambda a: _undone(a, drafted.id))
    with pytest.raises(NotUndoable):
        as_admin(lambda a: _undone(a, undo.id))

    assert still.state is LoadState.WRITTEN and undo.removed == 2
