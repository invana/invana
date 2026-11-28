"""A delete answers what it takes and what blocks it, and refuses while anything blocks it.

No graph database is read: the Graph's connection points nowhere and AirRoutes is published without a connector.
"""

from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

from invana.backend.core.config import Settings
from tests.api.test_connections import _bearer
from tests.api.test_model_health import _airroutes
from tests.conftest import Account

GRAPH = "/api/graphs/airways"
AIRPORTS = {"kind": "plan", "plan": {"start": {"type": "AirRoutes.airport"}}}
SPEC = {"rows": [{"panels": [{"id": "airports", "kind": "table", "title": "Airports", "source": AIRPORTS}]}]}


@pytest.fixture
def owner(client: TestClient, add_user: Callable[..., Account]) -> dict[str, str]:
    return _bearer(client, add_user("grace"))


def test_a_model_is_blocked_by_its_world_and_a_world_by_its_board_until_each_lets_go(
    client: TestClient, settings: Settings, owner: dict[str, str]
) -> None:
    model = _airroutes(client, settings, owner, "grace")
    assert client.post(f"{GRAPH}/worlds", json={"name": "ports", "models": ["AirRoutes"]}, headers=owner).is_success
    board = client.post(f"{GRAPH}/boards", json={"title": "routes", "world": "ports", "spec": SPEC}, headers=owner)
    assert board.status_code == 201, board.text

    impact = client.get(f"{model}/delete-impact", headers=owner).json()
    refused = client.delete(model, headers=owner)
    world_refused = client.delete(f"{GRAPH}/worlds/ports", headers=owner)

    assert (impact["can_delete"], impact["undoable"]) == (False, False)
    assert [(b["kind"], b["name"]) for b in impact["blocked_by"]] == [("world", "ports")]
    assert {g["kind"]: g["count"] for g in impact["goes_with"]} == {"version": 1}
    assert (refused.status_code, refused.json()["code"]) == (409, "delete_blocked")
    assert refused.json()["blocked_by"] == impact["blocked_by"]
    assert (world_refused.status_code, world_refused.json()["blocked_by"][0]["name"]) == (409, "routes")

    assert client.delete(f"{GRAPH}/boards/{board.json()['id']}", headers=owner).status_code == 204
    assert client.get(f"{GRAPH}/worlds/ports/delete-impact", headers=owner).json()["can_delete"] is True
    assert client.delete(f"{GRAPH}/worlds/ports", headers=owner).status_code == 204
    assert client.delete(model, headers=owner).status_code == 204
    assert client.get(model, headers=owner).status_code == 404


def test_a_connection_is_blocked_by_its_graph_and_the_graph_takes_everything_in_it(
    client: TestClient, settings: Settings, owner: dict[str, str], add_user: Callable[..., Account]
) -> None:
    _airroutes(client, settings, owner, "grace")
    connection = client.get("/api/connections", headers=owner).json()[0]["id"]
    other = _bearer(client, add_user("ada"))

    blocked = client.get(f"/api/connections/{connection}/delete-impact", headers=owner).json()
    refused = client.delete(f"/api/connections/{connection}", headers=owner)
    graph = client.get(f"{GRAPH}/delete-impact", headers=owner).json()

    assert [(b["kind"], b["name"]) for b in blocked["blocked_by"]] == [("graph", "airways")]
    assert (refused.status_code, refused.json()["code"]) == (409, "delete_blocked")
    assert (graph["can_delete"], graph["blocked_by"]) == (True, [])
    assert {g["kind"]: g["names"] for g in graph["goes_with"]} == {"model": ["AirRoutes"]}
    assert client.get(f"{GRAPH}/delete-impact", headers=other).status_code == 404

    assert client.delete(GRAPH, headers=owner).status_code == 204
    assert client.get(f"/api/connections/{connection}/delete-impact", headers=owner).json()["can_delete"] is True
    assert client.delete(f"/api/connections/{connection}", headers=owner).status_code == 204
