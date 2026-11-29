"""A draft's edits: one row per difference, each with who made it, kept with the version once it is published.

Runs against ``neo4j-test``, ``s3-test`` and ``postgres-test``, on the ``Air`` model of the Graph Data tests.
"""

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
