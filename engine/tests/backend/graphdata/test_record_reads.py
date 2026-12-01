"""Records: a type's records read back in key order, one record with who wrote each value, and its history.

Runs against ``neo4j-test``, ``s3-test`` and ``postgres-test``, on the ``Air`` model of ``test_loads``.
"""

from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

from invana.backend.core.errors import ValidationFailed
from invana.backend.graphdata.errors import RecordNotFound
from invana.backend.graphdata.loads import How, RecordKind
from invana.backend.graphdata.records import edge_type_counts, get_record, list_records, record_history
from invana.backend.graphdata.run import Acting
from invana.backend.graphs.graphs import get_graph
from tests.api.test_connections import _bearer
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


def _read(act: Callable, read: Callable, **kwargs: object) -> object:
    async def go(a: Acting) -> object:
        return await read(a, await get_graph(a.session, "air", a.principal.user_id), model="Air", **kwargs)

    return act(go)


@pytest.mark.usefixtures("bucket", "air")
def test_records_read_back_in_key_order_with_their_source_who_wrote_each_value_and_their_history(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    owner_account = add_user("grace")
    _model(client, _bearer(client, owner_account))
    load = _acting(client, _principal(client, owner_account))
    first, _ = load(lambda a: _loaded(a, "Airport", **_file("airports.csv", AIRPORTS)))
    load(lambda a: _loaded(a, "Country", **_file("countries.csv", COUNTRIES)))
    load(lambda a: _loaded(a, "In", source=("routes", "public.airport_in")))
    second, _ = load(lambda a: _loaded(a, "Airport", **_file("airports.csv", AIRPORTS_AGAIN)))
    read = _acting(client, _principal(client, owner_account))

    page = _read(read, list_records, type="Airport", limit=2)
    following = _read(read, list_records, type="Airport", limit=2, after=page.next)
    back = _read(read, list_records, type="Airport", limit=2, before=following.previous)
    two_runways = _read(read, list_records, type="Airport", where={"runways": "2"})
    found = _read(read, list_records, type="Airport", q="UC")
    ber = _read(read, get_record, type="Airport", key="BER")
    history = _read(read, record_history, type="Airport", key="BER")

    async def edge_totals(a: Acting) -> object:
        return await edge_type_counts(a, await get_graph(a.session, "air", a.principal.user_id))

    edges = read(edge_totals)

    assert [r.key for r in page.records] == ["BER", "CDG"] and page.total == 3 and page.previous is None
    assert [r.key for r in following.records] == ["MUC"] and following.next is None and following.previous == "MUC"
    assert [r.key for r in back.records] == ["BER", "CDG"]
    assert [r.key for r in two_runways.records] == ["MUC"] and two_runways.total == 1
    assert [r.key for r in found.records] == ["MUC"]
    assert page.records[0].source.id == second.id and page.records[1].source.id == first.id
    assert "_inv_load_id" not in page.records[0].values and page.records[0].values["runways"] == 3
    values = {v.property: v for v in ber.values}
    assert values["runways"].written_by.id == second.id and values["name"].written_by.id == first.id
    assert values["location"].value == {"lat": 52.36, "lon": 13.5}
    assert (ber.provenance.load_id, ber.provenance.row) == (str(second.id), 1)
    assert [(e.type, e.direction, e.other, e.count) for e in ber.edges] == [("Air.In", "out", "Air.Country", 1)]
    assert [(c.model, c.type, c.source, c.target, c.count) for c in edges] == [("Air", "In", "Airport", "Country", 2)]
    assert [(e.load.id, e.kind) for e in history] == [(second.id, RecordKind.UPDATED), (first.id, RecordKind.CREATED)]
    assert [(c.property, c.before, c.after) for c in history[0].changes] == [("runways", 2, 3)]


@pytest.mark.usefixtures("bucket", "air")
def test_a_guardrail_masks_values_and_history_and_what_is_not_there_is_not_found(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    owner_account = add_user("grace")
    owner = _bearer(client, owner_account)
    _model(client, owner)
    act = _acting(client, _principal(client, owner_account))
    act(lambda a: _loaded(a, "Airport", **_file("airports.csv", AIRPORTS)))
    rail = {"name": "names", "rule": "masked", "target": "Air.Airport.name"}
    assert client.post("/api/graphs/air/guardrails", json=rail, headers=owner).status_code == 201
    hidden = {"name": "runways", "rule": "never_leaves", "target": "Air.Airport.runways"}
    assert client.post("/api/graphs/air/guardrails", json=hidden, headers=owner).status_code == 201

    ber = _read(act, get_record, type="Airport", key="BER")
    history = _read(act, record_history, type="Airport", key="BER")
    with pytest.raises(ValidationFailed, match="guardrail"):
        _read(act, list_records, type="Airport", where={"runways": "2"})
    with pytest.raises(RecordNotFound):
        _read(act, get_record, type="Airport", key="NOPE")
    with pytest.raises(RecordNotFound):
        _read(act, get_record, type="In", key="BER")

    values = {v.property: v.value for v in ber.values}
    assert values["name"] == "•••" and "runways" not in values
    assert {c.property: c.after for c in history[-1].changes}.get("name") == "•••"
    assert all(c.property != "runways" for e in history for c in e.changes)
    assert history[-1].load.how is How.UPLOAD
