"""A draft's edits: one row per difference, each with who made it, kept with the version once it is published.

Runs against ``neo4j-test``, ``s3-test`` and ``postgres-test``, on the ``Air`` model of the Graph Data tests.
"""

import uuid
from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

from tests.api.test_connections import _bearer
from tests.api.test_storage import bucket  # noqa: F401 - the fixture
from tests.backend.graphdata.test_loads import _model, air  # noqa: F401 - the fixture
from tests.conftest import Account

MODELS = "/api/graphs/air/models"


def _changes(client: TestClient, headers: dict, model: str, number: int) -> list[tuple]:
    response = client.get(f"{MODELS}/{model}/versions/{number}/changes", headers=headers)
    assert response.status_code == 200, response.text
    return [(c["op"], c["kind"], c["target"], c["actor_kind"], c["actor"]) for c in response.json()]


@pytest.mark.usefixtures("bucket", "air")
def test_each_edit_names_who_made_it_an_import_is_one_row_and_the_rows_outlive_the_publish(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    owner = _bearer(client, add_user("grace"))
    _model(client, owner)  # three types added by hand, then published as v1
    client.post(f"{MODELS}/Air/draft", headers=owner)
    airport = next(t for t in client.get(f"{MODELS}/Air", headers=owner).json()["draft_version"]["node_types"])
    opened = {"properties": [*airport["properties"], {"name": "opened", "range": "date"}]}
    client.patch(f"{MODELS}/Air/draft/node-types/{airport['key']}", json=opened, headers=owner)
    client.post(f"{MODELS}/from-starter/airroutes", headers=owner)

    edit = client.get(f"{MODELS}/Air/versions/2/changes", headers=owner).json()[0]

    assert _changes(client, owner, "Air", 1) == [
        ("add", "node_type", "Airport", "user", "grace"),
        ("add", "node_type", "Country", "user", "grace"),
        ("add", "edge_type", "In", "user", "grace"),
    ]
    assert _changes(client, owner, "Air", 2) == [("add", "property", "Airport.opened", "user", "grace")]
    assert (edit["target_key"], edit["before"], edit["after"]["range"]) == (airport["key"], None, "date")
    assert _changes(client, owner, "AirRoutes", 1) == [("import", "model", "AirRoutes", "user", "grace")]


@pytest.mark.usefixtures("bucket", "air")
def test_a_refused_edit_leaves_no_row(client: TestClient, add_user: Callable[..., Account]) -> None:
    owner = _bearer(client, add_user("grace"))
    _model(client, owner)
    client.post(f"{MODELS}/Air/draft", headers=owner)

    twice = client.post(f"{MODELS}/Air/draft/node-types", json={"name": "Airport"}, headers=owner)

    assert twice.status_code in (409, 422), twice.text
    assert _changes(client, owner, "Air", 2) == []


@pytest.mark.usefixtures("bucket", "air")
def test_a_type_s_history_runs_across_versions_and_the_graph_s_history_pages_and_exports(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    owner = _bearer(client, add_user("grace"))
    _model(client, owner)
    client.post(f"{MODELS}/Air/draft", headers=owner)
    airport = next(t for t in client.get(f"{MODELS}/Air", headers=owner).json()["draft_version"]["node_types"])
    opened = {"properties": [*airport["properties"], {"name": "opened", "range": "date"}]}
    client.patch(f"{MODELS}/Air/draft/node-types/{airport['key']}", json=opened, headers=owner)

    kind = client.get(f"{MODELS}/Air/types/{airport['key']}/history", headers=owner).json()
    page = client.get("/api/graphs/air/history", params={"limit": 2}, headers=owner).json()
    later = client.get(
        "/api/graphs/air/history", params={"limit": 2, "offset": 2, "until": page["until"]}, headers=owner
    ).json()
    only = client.get("/api/graphs/air/history", params={"action": "draft_started"}, headers=owner).json()
    other = client.get("/api/graphs/air/history", params={"model": "Nope"}, headers=owner).json()
    csv = client.get("/api/graphs/air/history.csv", params={"action": "draft_started"}, headers=owner)

    assert [(c["version"], c["version_state"], c["target"], c["actor"]) for c in kind] == [
        (2, "draft", "Airport.opened", "grace"),
        (1, "active", "Airport", "grace"),
    ]
    assert kind[0]["published_at"] is None and kind[1]["published_at"] is not None
    assert len(page["events"]) == 2 and page["total"] == 3 and page["events"][0]["action"] == "draft_started"
    assert {e["id"] for e in page["events"]}.isdisjoint(e["id"] for e in later["events"])
    assert [e["action"] for e in only["events"]] == ["draft_started"] and only["events"][0]["detail"]["model"] == "Air"
    assert other["total"] == 0
    assert csv.headers["content-type"].startswith("text/csv") and csv.headers["content-disposition"].startswith(
        "attachment"
    )
    assert csv.text.splitlines()[0] == "when,action,who,via,detail" and len(csv.text.splitlines()) == 2


@pytest.mark.usefixtures("bucket", "air")
def test_history_refuses_a_page_past_the_limit_and_a_type_the_model_never_had(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    owner = _bearer(client, add_user("grace"))
    _model(client, owner)

    wide = client.get("/api/graphs/air/history", params={"limit": 500}, headers=owner)
    missing = client.get(f"{MODELS}/Air/types/{uuid.uuid4()}/history", headers=owner)
    stranger = _bearer(client, add_user("ada"))

    assert wide.status_code == 422 and missing.status_code == 404
    assert client.get("/api/graphs/air/history", headers=stranger).status_code == 404
