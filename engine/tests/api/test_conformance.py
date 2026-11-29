"""Conformance: the nodes whose values break the active versions' rules, counted after a publish, a load and on demand.

Runs against ``neo4j-test``, ``s3-test`` and ``postgres-test``, on the ``Air`` model of the Graph Data tests.
"""

from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

from tests.api.test_connections import _bearer
from tests.api.test_graphdata import AIRPORT, GRAPH, _settled
from tests.api.test_storage import bucket  # noqa: F401 - the fixture
from tests.backend.graphdata.test_loads import AIRPORTS, _model, air  # noqa: F401 - the fixture
from tests.conftest import Account


@pytest.mark.usefixtures("bucket", "air")
def test_a_rule_published_over_data_that_breaks_it_shows_on_conformance_and_in_the_day(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    owner = _bearer(client, add_user("grace"))
    _model(client, owner)
    load = client.post(f"{GRAPH}/loads/upload", params=AIRPORT, content=AIRPORTS, headers=owner).json()
    client.post(f"{GRAPH}/loads/{load['id']}/run", headers=owner)
    _settled(client, load["id"], owner)  # BER has 2 runways, CDG 4
    before = client.get(f"{GRAPH}/conformance", headers=owner).json()  # counted as the load settled
    client.post(f"{GRAPH}/models/Air/draft", headers=owner)
    types = client.get(f"{GRAPH}/models/Air", headers=owner).json()["draft_version"]["node_types"]
    airport = next(t for t in types if t["name"] == "Airport")
    at_least_three = [p | {"constraint": {"min": 3}} if p["name"] == "runways" else p for p in airport["properties"]]
    patch = {"properties": at_least_three}
    client.patch(f"{GRAPH}/models/Air/draft/node-types/{airport['key']}", json=patch, headers=owner)
    assert client.post(f"{GRAPH}/models/Air/publish", json={"note": "three runways"}, headers=owner).status_code == 200

    after = client.get(f"{GRAPH}/conformance", headers=owner).json()
    again = client.post(f"{GRAPH}/conformance", headers=owner).json()
    day = client.get(f"{GRAPH}/activity", params={"days": 7}, headers=owner).json()["days"][-1]
    info = client.get(GRAPH, headers=owner).json()

    assert before["breaking"] == 0 and before["checked_at"] is not None
    top = after["counts"][0]
    assert (top["type"], top["property"], top["rule"], top["limit"], top["breaking"]) == (
        "Airport",
        "runways",
        "min",
        "3.0",
        1,
    )
    assert (after["breaking"], after["breaking_types"], after["in_step"]) == (1, 1, after["rules"] - 1)
    assert again["breaking"] == 1 and day["breaking"] == 1 and info["breaking"] == 1
    assert [(t["type"], t["breaking"]) for t in after["by_type"]] == [("Airport", 1), ("Country", 0)]


@pytest.mark.usefixtures("bucket", "air")
def test_conformance_of_another_persons_graph_is_not_found(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    owner = _bearer(client, add_user("grace"))
    _model(client, owner)
    stranger = _bearer(client, add_user("ada"))

    assert client.get(f"{GRAPH}/conformance", headers=stranger).status_code == 404
    assert client.post(f"{GRAPH}/conformance", headers=stranger).status_code == 404
