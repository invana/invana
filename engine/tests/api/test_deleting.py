"""A delete answers what it takes and what blocks it, and refuses while anything blocks it.

No graph database is read: the Graph's connection points nowhere and AirRoutes is published without a connector.
"""

from collections.abc import Callable
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from invana.backend.access.identity.models import User
from invana.backend.access.record.recorder import UsageDaily
from invana.backend.core.config import Settings
from tests.api.test_connections import NEO4J, _bearer, neo4j_graph  # noqa: F401 - a fixture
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


def test_deleting_a_graph_folds_its_worlds_usage_onto_the_rows_with_no_world(
    client: TestClient, settings: Settings, owner: dict[str, str]
) -> None:
    _airroutes(client, settings, owner, "grace")
    connection = client.get("/api/connections", headers=owner).json()[0]["id"]
    assert client.post(f"{GRAPH}/worlds", json={"name": "ports", "models": ["AirRoutes"]}, headers=owner).is_success
    world = client.get(f"{GRAPH}/worlds/ports", headers=owner).json()["id"]
    today = datetime.now(UTC).date()

    async def seed() -> None:
        async with client.app.state.database.session() as session:
            grace = await session.scalar(select(User.id).where(User.username == "grace"))
            for world_id, calls in ((None, 3), (world, 4)):  # the same key, but for the World
                session.add(
                    UsageDaily(
                        day=today,
                        connection_id=connection,
                        tool="read_schema",
                        user_id=grace,
                        world_id=world_id,
                        calls=calls,
                        refused=0,
                        failed=0,
                        duration_buckets=[0] * 15,
                        tokens_in=0,
                        tokens_out=0,
                    )
                )

    async def rows() -> list[tuple[object, int]]:
        async with client.app.state.database.session() as session:
            return [(r.world_id, r.calls) for r in await session.scalars(select(UsageDaily))]

    client.portal.call(seed)
    deleted = client.delete(GRAPH, headers=owner)

    assert deleted.status_code == 204, deleted.text
    assert client.portal.call(rows) == [(None, 7)]


def test_a_graphs_delete_impact_says_what_its_database_held_and_is_empty_before_it_was_read(
    client: TestClient,
    owner: dict[str, str],
    neo4j_graph: None,  # noqa: F811
) -> None:
    db = client.post(
        "/api/connections", json={"name": "people", "kind": "neo4j", "config": NEO4J}, headers=owner
    ).json()
    client.post("/api/graphs", json={"name": "people", "connection_id": db["id"]}, headers=owner)
    unread = client.get("/api/graphs/people/delete-impact", headers=owner).json()
    client.post(f"/api/connections/{db['id']}/check", headers=owner)

    read = client.get("/api/graphs/people/delete-impact", headers=owner).json()
    connection_impact = client.get(f"/api/connections/{db['id']}/delete-impact", headers=owner).json()

    assert unread["database"] is None
    assert (read["database"]["nodes"], read["database"]["edges"]) == (3, 2) and read["database"]["read_at"]
    assert connection_impact["database"] is None  # only a Graph's impact says it


def test_a_graph_counts_the_policies_with_a_model_in_it_and_only_the_owners(
    client: TestClient, settings: Settings, owner: dict[str, str], add_user: Callable[..., Account]
) -> None:
    other = _bearer(client, add_user("ada"))
    _airroutes(client, settings, owner, "grace")
    models = [{"graph": "airways", "model": "AirRoutes", "default_level": "readable"}]
    made = client.post("/api/policies", json={"name": "routes", "models": models}, headers=owner)
    assert made.status_code == 201, made.text

    covered = client.get("/api/graphs/airways", headers=owner).json()["policies"]

    assert covered == 2  # the built-in and the one with a model in it
    assert client.get("/api/graphs", headers=other).json() == []
    assert [g["policies"] for g in client.get("/api/graphs", headers=owner).json()] == [2]
