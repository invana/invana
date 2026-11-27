"""What a connection holds, how it is used, and its Overview and Usage boards.

Runs against Neo4j and TinkerGraph from the compose ``test`` profile; each test loads a three-node graph there and
wipes it afterwards.
"""

from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

from invana.backend.access.roles import Role
from tests.api.test_connections import GREMLIN, NEO4J, _bearer, gremlin_graph, neo4j_graph  # noqa: F401 - fixtures
from tests.conftest import Account


def _figures(stats: dict) -> dict:
    return {f["key"]: f["value"] for f in stats["figures"]}


@pytest.mark.parametrize(
    ("kind", "config", "graph", "indexed"),
    [("neo4j", NEO4J, "neo4j_graph", True), ("tinkergraph", GREMLIN, "gremlin_graph", False)],
)
def test_stats_reads_what_a_graph_holds_and_keeps_it_when_the_source_stops_answering(
    kind: str,
    config: dict,
    graph: str,
    indexed: bool,
    request: pytest.FixtureRequest,
    client: TestClient,
    add_user: Callable[..., Account],
) -> None:
    request.getfixturevalue(graph)
    admin = _bearer(client, add_user("grace", role=Role.ADMIN))
    created = client.post("/api/connections", json={"name": "people", "kind": kind, "config": config}, headers=admin)
    url = f"/api/connections/{created.json()['id']}"

    read = client.get(f"{url}/stats", headers=admin)
    listed = client.get("/api/connections", headers=admin).json()[0]["stats"]
    gone = {"uri": "bolt://localhost:1", "password": "x"} if kind == "neo4j" else {"url": "ws://localhost:1/gremlin"}
    client.patch(url, json={"config": gone}, headers=admin)
    unreachable = client.get(f"{url}/stats", headers=admin)
    kept = client.get("/api/connections", headers=admin).json()[0]["stats"]

    figures = _figures(read.json())
    assert read.status_code == 200
    assert {k: figures[k] for k in ("nodes", "relationships", "labels", "relationship_types", "in_a_model")} == {
        "nodes": 3,
        "relationships": 2,
        "labels": 2,
        "relationship_types": 2,
        "in_a_model": 0,
    }
    assert ("indexes" in figures) is indexed  # TinkerGraph manages no indexes, so it has no such figure
    assert "store_bytes" not in figures  # nothing produces it yet: left out, not zero
    assert listed == read.json()
    assert (unreachable.status_code, unreachable.json()["code"]) == (502, "source_unavailable")
    assert kept == read.json()


@pytest.mark.usefixtures("neo4j_graph")
def test_every_call_is_counted_by_the_engine_and_only_admins_see_how_a_connection_is_used(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    admin = _bearer(client, add_user("grace", role=Role.ADMIN))
    analyst = _bearer(client, add_user("ada"))
    created = client.post("/api/connections", json={"name": "people", "kind": "neo4j", "config": NEO4J}, headers=admin)
    url = f"/api/connections/{created.json()['id']}"
    client.patch(f"{url}/tools", json={"access": {"read_schema": ["admin"]}}, headers=admin)

    client.get(f"{url}/schema", headers=admin)
    client.get(f"{url}/schema", headers=admin)
    client.get(f"{url}/nodes", params={"label": "Person"}, headers=admin)
    usage = client.get(f"{url}/usage", headers=admin).json()
    listed = client.get("/api/connections/usage", headers=admin).json()
    by_analyst = [
        client.get(f"{url}/usage", headers=analyst),
        client.get(f"{url}/board", params={"tab": "usage"}, headers=analyst),
    ]
    own = client.get("/api/connections/usage", headers=analyst)
    client.get(f"{url}/stats", headers=analyst)
    overview = client.get(f"{url}/board", headers=analyst).json()

    assert (usage["calls"], usage["refused"], usage["failed"]) == (3, 0, 0)
    assert usage["p50_ms"] is not None and usage["p95_ms"] >= usage["p50_ms"]
    assert {r["name"]: r["calls"] for r in usage["by_tool"]} == {"read_schema": 2, "read_records": 1}
    assert usage["by_person"] == [{"name": "grace", "calls": 3}]
    assert usage["by_world"] == [{"name": "No World", "calls": 3}]
    assert len(usage["per_day"]) == 30 and usage["per_day"][-1]["calls"] == 3
    assert (usage["tokens_in"], usage["by_dataset"], usage["by_llm"]) == (None, None, None)
    assert (listed["calls"], listed["refused"], listed["failed"]) == (3, 0, 0)
    assert [(c["calls"], c["top_person"]) for c in listed["connections"]] == [(3, "grace")]
    assert [r.status_code for r in by_analyst] == [403, 403]
    assert own.status_code == 200 and own.json()["calls"] == 0  # a person's figures count their own calls
    assert [p["title"] for row in overview["rows"] for p in row["panels"]] == ["What it holds"]  # no use for analysts


@pytest.mark.usefixtures("neo4j_graph")
def test_a_refused_call_is_recorded_once_counted_and_shown_with_why(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    admin = _bearer(client, add_user("grace", role=Role.ADMIN))
    created = client.post("/api/connections", json={"name": "people", "kind": "neo4j", "config": NEO4J}, headers=admin)
    url = f"/api/connections/{created.json()['id']}"
    client.patch(f"{url}/tools", json={"access": {"read_schema": []}}, headers=admin)

    refused = client.get(f"{url}/schema", headers=admin)
    events = client.get("/api/access/events", headers=admin).json()["events"]
    usage = client.get(f"{url}/usage", headers=admin).json()
    board = client.get(f"{url}/board", params={"tab": "usage"}, headers=admin).json()

    assert refused.status_code == 403
    assert [e["action"] for e in events if e["outcome"] == "denied"] == ["tool_called"]  # not also access_denied
    assert (usage["calls"], usage["refused"], usage["p95_ms"]) == (1, 1, None)
    [latest] = usage["latest_refused"]
    assert (latest["who"], latest["tool"]) == ("grace", "read_schema") and "not allowed" in latest["why"]
    kinds = [p["kind"] for row in board["rows"] for p in row["panels"]]
    assert kinds == ["grid", "timeseries", "ranked", "ranked", "ranked", "table"]
    grid = {t["label"]: t for t in board["rows"][0]["panels"][0]["options"]["tiles"]}
    assert set(grid) == {"Calls", "Refused", "Failed"}  # no timed call: p50 and p95 are left out
    assert grid["Refused"]["flag"] is True
