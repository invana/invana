"""What a connection holds, how it is used, and its Overview and Usage boards.

Runs against Neo4j and TinkerGraph from the compose ``test`` profile; each test loads a three-node graph there and
wipes it afterwards.
"""

from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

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
    owner = _bearer(client, add_user("grace"))
    created = client.post("/api/connections", json={"name": "people", "kind": kind, "config": config}, headers=owner)
    url = f"/api/connections/{created.json()['id']}"

    read = client.get(f"{url}/stats", headers=owner)
    listed = client.get("/api/connections", headers=owner).json()[0]["stats"]
    gone = {"uri": "bolt://localhost:1", "password": "x"} if kind == "neo4j" else {"url": "ws://localhost:1/gremlin"}
    client.patch(url, json={"config": gone}, headers=owner)
    unreachable = client.get(f"{url}/stats", headers=owner)
    kept = client.get("/api/connections", headers=owner).json()[0]["stats"]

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
def test_every_call_is_counted_by_the_engine_and_a_person_sees_only_their_own_figures(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    owner = _bearer(client, add_user("grace"))
    other = _bearer(client, add_user("ada"))
    created = client.post("/api/connections", json={"name": "people", "kind": "neo4j", "config": NEO4J}, headers=owner)
    url = f"/api/connections/{created.json()['id']}"

    client.get(f"{url}/schema", headers=owner)
    client.get(f"{url}/schema", headers=owner)
    client.get(f"{url}/nodes", params={"label": "Person"}, headers=owner)
    usage = client.get(f"{url}/usage", headers=owner).json()
    listed = client.get("/api/connections/usage", headers=owner).json()
    by_other = [
        client.get(f"{url}/usage", headers=other),
        client.get(f"{url}/board", params={"tab": "usage"}, headers=other),
    ]
    own = client.get("/api/connections/usage", headers=other)

    assert (usage["calls"], usage["refused"], usage["failed"]) == (3, 0, 0)
    assert usage["p50_ms"] is not None and usage["p95_ms"] >= usage["p50_ms"]
    assert {r["name"]: r["calls"] for r in usage["by_tool"]} == {"read_schema": 2, "read_records": 1}
    assert usage["by_person"] == [{"name": "grace", "calls": 3}]
    assert usage["by_world"] == [{"name": "No World", "calls": 3}]
    assert len(usage["per_day"]) == 30 and usage["per_day"][-1]["calls"] == 3
    assert (usage["tokens_in"], usage["by_dataset"], usage["by_llm"]) == (None, None, None)
    assert (listed["calls"], listed["refused"], listed["failed"]) == (3, 0, 0)
    assert [(c["calls"], c["top_person"]) for c in listed["connections"]] == [(3, "grace")]
    assert [r.status_code for r in by_other] == [404, 404]  # another person's connection is not found
    assert own.status_code == 200 and own.json()["calls"] == 0  # a person's figures count their own calls


@pytest.mark.usefixtures("neo4j_graph")
def test_a_refused_call_is_recorded_once_counted_and_shown_with_why(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    owner = _bearer(client, add_user("grace"))
    created = client.post("/api/connections", json={"name": "people", "kind": "neo4j", "config": NEO4J}, headers=owner)
    url = f"/api/connections/{created.json()['id']}"
    client.patch(f"{url}/tools", json={"access": {"read_schema": False}}, headers=owner)

    refused = client.get(f"{url}/schema", headers=owner)
    calls = client.get("/api/access/tool-calls", headers=owner).json()["calls"]
    denied = client.get("/api/access/activity", params={"action": "access_denied"}, headers=owner).json()["events"]
    usage = client.get(f"{url}/usage", headers=owner).json()
    board = client.get(f"{url}/board", params={"tab": "usage"}, headers=owner).json()

    assert refused.status_code == 403
    assert [c["outcome"] for c in calls] == ["refused"] and denied == []  # recorded once, not also access_denied
    assert (usage["calls"], usage["refused"], usage["p95_ms"]) == (1, 1, None)
    [latest] = usage["latest_refused"]
    assert (latest["who"], latest["tool"]) == ("grace", "read_schema") and "is off" in latest["why"]
    kinds = [p["kind"] for row in board["rows"] for p in row["panels"]]
    assert kinds == ["grid", "timeseries", "ranked", "ranked", "ranked", "table"]
    grid = {t["label"]: t for t in board["rows"][0]["panels"][0]["options"]["tiles"]}
    assert set(grid) == {"Calls", "Refused", "Failed"}  # no timed call: p50 and p95 are left out
    assert grid["Refused"]["flag"] is True
