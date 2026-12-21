"""Graph Data through the API: an upload loaded, read back and undone; what a role or a file may not do, refused.

Runs against ``neo4j``, ``s3`` and ``postgres``, on the ``Air`` model of the Graph Data tests.
A run and an undo answer at once, so the tests poll the load until it settles.
"""

import time
from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.api.test_connections import _bearer
from tests.api.test_storage import bucket  # noqa: F401 - the fixture
from tests.backend.graphdata.test_loads import AIRPORTS, _model, air  # noqa: F401 - the fixture
from tests.conftest import Account

GRAPH = "/api/graphs/air"
AIRPORT = {"model": "Air", "type": "Airport", "name": "airports.csv"}


def _settled(client: TestClient, load_id: str, headers: dict[str, str]) -> dict[str, Any]:
    """The load once it is no longer running."""
    for _ in range(200):
        load = client.get(f"{GRAPH}/loads/{load_id}", headers=headers).json()
        if load["state"] != "running":
            return load
        time.sleep(0.05)
    raise AssertionError(f"load {load_id} still running")


@pytest.mark.usefixtures("bucket", "air")
def test_a_model_is_counted_for_its_page(client: TestClient, add_user: Callable[..., Account]) -> None:
    owner = _bearer(client, add_user("grace"))
    _model(client, owner)
    hiding = {"name": "no-countries", "models": ["Air"], "hidden": [{"model": "Air", "type": "Country"}]}
    assert client.post(f"{GRAPH}/worlds", json=hiding, headers=owner).status_code == 201
    load = client.post(f"{GRAPH}/loads/upload", params=AIRPORT, content=AIRPORTS, headers=owner).json()
    client.post(f"{GRAPH}/loads/{load['id']}/run", headers=owner)
    _settled(client, load["id"], owner)

    counted = client.get(f"{GRAPH}/models/Air/counts", headers=owner).json()
    nowhere = client.get(f"{GRAPH}/models/Nowhere/counts", headers=owner)

    assert {(c["kind"], c["type"], c["count"]) for c in counted["types"]} == {
        ("node", "Airport", 2),
        ("node", "Country", 0),
        ("edge", "In", 0),
    }
    assert (counted["records"], counted["nodes"], counted["edges"], counted["stitches"]) == (2, 2, 0, 0)
    assert counted["worlds"] == {"seeing": 2, "of": 2, "hidden_in": ["no-countries"]}
    assert nowhere.status_code == 404


REFUSED_RUNWAYS = [{"code": "value.range", "property": "runways", "rows": 1}]  # XXX's runways read "two"


@pytest.mark.usefixtures("bucket", "air")
def test_an_upload_is_mapped_previewed_run_read_back_and_undone(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    owner = _bearer(client, add_user("grace"))
    client.patch("/api/auth/me", json={"display_name": "Grace Hopper"}, headers=owner)
    _model(client, owner)

    made = client.post(f"{GRAPH}/loads/upload", params=AIRPORT, content=AIRPORTS, headers=owner)
    load = made.json()
    mapping = load["mapping"] | {"columns": load["mapping"]["columns"] | {"name": None}}
    remapped = client.patch(f"{GRAPH}/loads/{load['id']}", json={"mapping": mapping}, headers=owner).json()
    preview = client.post(f"{GRAPH}/loads/{load['id']}/preview", headers=owner).json()
    started = client.post(f"{GRAPH}/loads/{load['id']}/run", headers=owner)
    written = _settled(client, load["id"], owner)
    runways = client.get(f"{GRAPH}/loads/{load['id']}/changes", params={"property": "runways"}, headers=owner).json()
    refused = client.get(f"{GRAPH}/loads/{load['id']}/refusals", headers=owner).json()
    refused_csv = client.get(f"{GRAPH}/loads/{load['id']}/refusals.csv", headers=owner)
    the_file = client.get(f"{GRAPH}/loads/{load['id']}/file", headers=owner)
    records = client.get(f"{GRAPH}/models/Air/types/Airport/records", headers=owner).json()
    type_counts = client.get(f"{GRAPH}/records/counts", headers=owner).json()
    ber = client.get(f"{GRAPH}/models/Air/types/Airport/records/BER", headers=owner).json()
    history = client.get(f"{GRAPH}/models/Air/types/Airport/records/BER/history", headers=owner).json()
    undo_preview = client.get(f"{GRAPH}/loads/{load['id']}/undo/preview", headers=owner).json()
    undoing = client.post(f"{GRAPH}/loads/{load['id']}/undo", headers=owner)
    undone = _settled(client, undoing.json()["id"], owner)
    listed = client.get(f"{GRAPH}/loads", params={"model": "Air", "type": "Airport", "by": "grace"}, headers=owner)
    tiles = client.get(f"{GRAPH}/loads/summary", headers=owner).json()
    load_counts = client.get(f"{GRAPH}/loads/counts", headers=owner).json()
    after = client.get(f"{GRAPH}/loads/{load['id']}", headers=owner).json()
    air_history = client.get(f"{GRAPH}/history", params={"model": "Air"}, headers=owner).json()

    assert (made.status_code, load["state"], load["by"], load["by_name"], load["match_key"]) == (
        201,
        "draft",
        "grace",
        "Grace Hopper",
        "code",  # the key of the version it pinned
    )
    assert load["columns"] == ["code", "name", "runways", "lat", "lon"] and load["type"] == "Airport"
    assert remapped["mapping"]["columns"]["name"] is None and remapped["preview"] is None
    assert (preview["created"], preview["refused"]) == (2, 1)
    assert (preview["refused_by"], preview["columns_mapped"]) == (REFUSED_RUNWAYS, 4)  # name is not loaded
    assert started.status_code == 202 and started.json()["state"] == "running"
    assert (written["state"], written["created"], written["refused"]) == ("partly", 2, 1)
    assert (written["written"], written["changes"], written["refused_by"], written["columns_mapped"]) == (
        2,
        6,
        REFUSED_RUNWAYS,
        4,
    )
    assert [(c["record_key"], c["before"], c["after"]) for c in runways["changes"]] == [
        ("BER", None, 2),
        ("CDG", None, 4),
    ]
    assert [r["code"] for r in refused["refusals"]] == ["value.range"]
    assert refused_csv.text.splitlines()[0] == "code,name,runways,lat,lon,reason"
    assert refused_csv.text.splitlines()[1].startswith("XXX,Nowhere,two,,,")
    assert the_file.content == AIRPORTS
    assert {(c["type"], c["count"]) for c in type_counts} == {("Airport", 2), ("Country", 0)}
    assert (records["total"], [r["key"] for r in records["records"]], records["searched"]) == (
        2,
        ["BER", "CDG"],
        ["code", "name"],  # the key and the first other string property
    )
    assert "name" not in {v["property"] for v in ber["values"]}  # unmapped, so never written
    assert ber["counts"] == {"values": len(ber["values"]), "edges": 0, "history": 1}  # the tabs, counted
    assert [e["kind"] for e in history] == ["created"]
    assert (
        undo_preview["removed"],
        undo_preview["restored"],
        undoing.status_code,
        undone["state"],
        undone["removed"],
    ) == (
        2,
        0,
        202,
        "written",
        2,
    )
    assert [x["how"] for x in listed.json()["loads"]] == ["undo", "upload"]
    assert load_counts == {"total": 2, "by_model": {"Air": 2}, "by_state": {"written": 1, "undone": 1}}
    assert tiles["loads"] == 1 and tiles["rows_refused"] == 1 and after["state"] == "undone"
    assert (tiles["by_state"], tiles["last"]["id"], tiles["last"]["by"], tiles["last"]["by_name"]) == (
        {"undone": 1},
        load["id"],
        "grace",
        "Grace Hopper",
    )
    # The model's loads kept, each named though no request made it.
    assert {
        (e["action"], e["username"], e["name"]) for e in air_history["events"] if e["action"].startswith("load_")
    } == {
        ("load_settled", "grace", "Grace Hopper"),
        ("load_undone", "grace", "Grace Hopper"),
    }


@pytest.mark.usefixtures("bucket", "air")
def test_a_large_file_a_written_load_and_a_missing_record_are_refused(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    owner = _bearer(client, add_user("grace"))
    _model(client, owner)
    draft = client.post(f"{GRAPH}/loads/upload", params=AIRPORT, content=AIRPORTS, headers=owner).json()
    client.post(f"{GRAPH}/loads/{draft['id']}/run", headers=owner)
    _settled(client, draft["id"], owner)
    again = client.post(f"{GRAPH}/loads/{draft['id']}/run", headers=owner)
    refused_csv = client.get(f"{GRAPH}/loads/{draft['id']}/refusals.csv", headers=owner)
    missing = client.get(f"{GRAPH}/models/Air/types/Airport/records/NOPE", headers=owner)
    state = client.app.state  # type: ignore[attr-defined]
    state.settings = state.settings.model_copy(update={"load_max_bytes": 10})
    too_large = client.post(f"{GRAPH}/loads/upload", params=AIRPORT, content=AIRPORTS, headers=owner)

    assert again.status_code == 409 and again.json()["code"] == "load.not_draft"
    assert refused_csv.text.splitlines()[1].startswith("XXX,Nowhere,two")
    assert missing.status_code == 404 and missing.json()["code"] == "record.not_found"
    assert too_large.status_code == 413 and too_large.json()["code"] == "load.too_large"
