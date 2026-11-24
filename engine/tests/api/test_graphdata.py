"""Graph Data through the API: an upload loaded, read back and undone; what a role or a file may not do, refused.

Runs against ``neo4j-test``, ``s3-test`` and ``postgres-test``, on the ``Air`` model of the Graph Data tests.
A run and an undo answer at once, so the tests poll the load until it settles.
"""

import time
from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient

from invana.backend.access.roles import Role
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
def test_an_upload_is_mapped_previewed_run_read_back_and_undone(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    admin, modeller = (
        _bearer(client, add_user("grace", role=Role.ADMIN)),
        _bearer(client, add_user("sam", role=Role.MODELLER)),
    )
    _model(client, admin)

    made = client.post(f"{GRAPH}/loads/upload", params=AIRPORT, content=AIRPORTS, headers=modeller)
    load = made.json()
    mapping = load["mapping"] | {"columns": load["mapping"]["columns"] | {"name": None}}
    remapped = client.patch(f"{GRAPH}/loads/{load['id']}", json={"mapping": mapping}, headers=modeller).json()
    preview = client.post(f"{GRAPH}/loads/{load['id']}/preview", headers=modeller).json()
    started = client.post(f"{GRAPH}/loads/{load['id']}/run", headers=modeller)
    written = _settled(client, load["id"], modeller)
    runways = client.get(f"{GRAPH}/loads/{load['id']}/changes", params={"property": "runways"}, headers=modeller).json()
    refused = client.get(f"{GRAPH}/loads/{load['id']}/refusals", headers=modeller).json()
    refused_csv = client.get(f"{GRAPH}/loads/{load['id']}/refusals.csv", headers=modeller)
    the_file = client.get(f"{GRAPH}/loads/{load['id']}/file", headers=modeller)
    records = client.get(f"{GRAPH}/models/Air/types/Airport/records", headers=modeller).json()
    type_counts = client.get(f"{GRAPH}/records/counts", headers=modeller).json()
    ber = client.get(f"{GRAPH}/models/Air/types/Airport/records/BER", headers=modeller).json()
    history = client.get(f"{GRAPH}/models/Air/types/Airport/records/BER/history", headers=modeller).json()
    undo_preview = client.get(f"{GRAPH}/loads/{load['id']}/undo/preview", headers=modeller).json()
    undoing = client.post(f"{GRAPH}/loads/{load['id']}/undo", headers=modeller)
    undone = _settled(client, undoing.json()["id"], modeller)
    listed = client.get(f"{GRAPH}/loads", params={"model": "Air", "type": "Airport", "by": "sam"}, headers=modeller)
    tiles = client.get(f"{GRAPH}/loads/summary", headers=modeller).json()
    load_counts = client.get(f"{GRAPH}/loads/counts", headers=modeller).json()
    after = client.get(f"{GRAPH}/loads/{load['id']}", headers=modeller).json()

    assert made.status_code == 201 and load["state"] == "draft" and load["by"] == "sam"
    assert load["columns"] == ["code", "name", "runways", "lat", "lon"] and load["type"] == "Airport"
    assert remapped["mapping"]["columns"]["name"] is None and remapped["preview"] is None
    assert (preview["created"], preview["refused"]) == (2, 1)
    assert started.status_code == 202 and started.json()["state"] == "running"
    assert (written["state"], written["created"], written["refused"]) == ("partly", 2, 1)
    assert (written["written"], written["changes"], written["refused_by_code"]) == (2, 6, {"value.range": 1})
    assert [(c["record_key"], c["before"], c["after"]) for c in runways["changes"]] == [
        ("BER", None, 2),
        ("CDG", None, 4),
    ]
    assert [r["code"] for r in refused["refusals"]] == ["value.range"]
    assert refused_csv.text.splitlines()[0] == "code,name,runways,lat,lon,reason"
    assert refused_csv.text.splitlines()[1].startswith("XXX,Nowhere,two,,,")
    assert the_file.content == AIRPORTS
    assert {(c["type"], c["count"]) for c in type_counts} == {("Airport", 2), ("Country", 0)}
    assert records["total"] == 2 and [r["key"] for r in records["records"]] == ["BER", "CDG"]
    assert "name" not in {v["property"] for v in ber["values"]}  # unmapped, so never written
    assert [e["kind"] for e in history] == ["created"]
    assert (undo_preview["removed"], undo_preview["restored"]) == (2, 0)
    assert undoing.status_code == 202 and (undone["state"], undone["removed"]) == ("written", 2)
    assert [x["how"] for x in listed.json()["loads"]] == ["undo", "upload"]
    assert load_counts == {"total": 2, "by_model": {"Air": 2}, "by_state": {"written": 1, "undone": 1}}
    assert tiles["loads"] == 1 and tiles["rows_refused"] == 1 and after["state"] == "undone"


@pytest.mark.usefixtures("bucket", "air")
def test_an_analyst_a_large_file_a_written_load_and_a_missing_record_are_refused(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    admin = _bearer(client, add_user("grace", role=Role.ADMIN))
    analyst = _bearer(client, add_user("ada"))
    _model(client, admin)
    rail = {"name": "names", "rule": "masked", "target": "Air.Airport.name"}
    client.post(f"{GRAPH}/guardrails", json=rail, headers=admin)

    by_analyst = client.post(f"{GRAPH}/loads/upload", params=AIRPORT, content=AIRPORTS, headers=analyst)
    draft = client.post(f"{GRAPH}/loads/upload", params=AIRPORT, content=AIRPORTS, headers=admin).json()
    run_by_analyst = client.post(f"{GRAPH}/loads/{draft['id']}/run", headers=analyst)
    client.post(f"{GRAPH}/loads/{draft['id']}/run", headers=admin)
    _settled(client, draft["id"], admin)
    again = client.post(f"{GRAPH}/loads/{draft['id']}/run", headers=admin)
    masked_csv = client.get(f"{GRAPH}/loads/{draft['id']}/refusals.csv", headers=admin)
    missing = client.get(f"{GRAPH}/models/Air/types/Airport/records/NOPE", headers=analyst)
    state = client.app.state  # type: ignore[attr-defined]
    state.settings = state.settings.model_copy(update={"load_max_bytes": 10})
    too_large = client.post(f"{GRAPH}/loads/upload", params=AIRPORT, content=AIRPORTS, headers=admin)

    assert by_analyst.status_code == 403 and "Create files" in by_analyst.json()["detail"]
    assert run_by_analyst.status_code == 403 and "Create records" in run_by_analyst.json()["detail"]
    assert again.status_code == 409 and again.json()["code"] == "load.not_draft"
    assert masked_csv.text.splitlines()[1].startswith("XXX,•••,two")
    assert missing.status_code == 404 and missing.json()["code"] == "record.not_found"
    assert too_large.status_code == 413 and too_large.json()["code"] == "load.too_large"
