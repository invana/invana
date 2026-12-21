"""Saving connections, keeping their secrets, and reading graphs through them.

The graph reads run against the e2e databases: throwaway Neo4j, Memgraph, TinkerGraph, ArcadeDB and
JanusGraph servers. Each test loads a three-node graph there and wipes it afterwards.
"""

import asyncio
import os
from collections.abc import Callable, Iterator
from typing import Any
from urllib.parse import quote

import asyncpg
import pytest
from fastapi.testclient import TestClient
from gremlin_python.driver.driver_remote_connection import DriverRemoteConnection
from gremlin_python.process.anonymous_traversal import traversal
from gremlin_python.process.graph_traversal import __
from neo4j import GraphDatabase
from sqlalchemy import make_url

from tests.conftest import Account

NEO4J = {"uri": os.environ.get("INVANA_TEST_NEO4J_URI", "bolt://localhost:7688"), "password": "testpassword"}
MEMGRAPH = {"uri": os.environ.get("INVANA_TEST_MEMGRAPH_URI", "bolt://localhost:7689"), "username": "", "password": ""}
GREMLIN = {"url": os.environ.get("INVANA_TEST_GREMLIN_URL", "ws://localhost:8183/gremlin")}
ARCADEDB = {
    "url": os.environ.get("INVANA_TEST_ARCADEDB_URL", "ws://localhost:8184/gremlin"),
    "username": "root",
    "password": "testpassword",
}
JANUSGRAPH = {"url": os.environ.get("INVANA_TEST_JANUSGRAPH_URL", "ws://localhost:8185/gremlin")}


def _cypher_graph(config: dict[str, Any]) -> Iterator[None]:
    """Ada knows Grace, who lives in London, in a test Bolt database."""
    with GraphDatabase.driver(config["uri"], auth=(config.get("username", "neo4j"), config["password"])) as driver:
        driver.execute_query("MATCH (n) DETACH DELETE n")
        driver.execute_query(
            "CREATE (a:Person {name: 'Ada'})-[:KNOWS {since: 2020}]->(g:Person {name: 'Grace'}),"
            " (g)-[:LIVES_IN]->(:City {name: 'London'})"
        )
        yield
        driver.execute_query("MATCH (n) DETACH DELETE n")


@pytest.fixture
def neo4j_graph() -> Iterator[None]:
    yield from _cypher_graph(NEO4J)


@pytest.fixture
def memgraph_graph() -> Iterator[None]:
    yield from _cypher_graph(MEMGRAPH)


def _gremlin_graph(config: dict[str, Any]) -> Iterator[None]:
    """The same graph in a test Gremlin Server."""
    connection = DriverRemoteConnection(
        config["url"], "g", username=config.get("username", ""), password=config.get("password", "")
    )
    g = traversal().with_(connection)
    g.V().drop().to_list()
    # Only ids come back, never whole elements: some servers' edge ids are custom types the driver cannot read.
    ada = g.add_v("Person").property("name", "Ada").id_().next()
    grace = g.add_v("Person").property("name", "Grace").id_().next()
    london = g.add_v("City").property("name", "London").id_().next()
    g.add_e("KNOWS").from_(__.V(ada)).to(__.V(grace)).property("since", 2020).count().next()
    g.add_e("LIVES_IN").from_(__.V(grace)).to(__.V(london)).count().next()
    yield
    g.V().drop().to_list()
    connection.close()


@pytest.fixture
def gremlin_graph() -> Iterator[None]:
    yield from _gremlin_graph(GREMLIN)


@pytest.fixture
def arcadedb_graph() -> Iterator[None]:
    yield from _gremlin_graph(ARCADEDB)


@pytest.fixture
def janusgraph_graph() -> Iterator[None]:
    yield from _gremlin_graph(JANUSGRAPH)


def _bearer(client: TestClient, account: Account) -> dict[str, str]:
    response = client.post("/api/auth/login", json={"username": account.username, "password": account.password})
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def test_the_installed_connectors_are_listed_from_their_manifests_and_an_unknown_one_is_refused(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    admin = _bearer(client, add_user("grace"))
    client.post("/api/connections", json={"name": "people", "kind": "neo4j", "config": NEO4J}, headers=admin)

    listed = {k["kind"]: k for k in client.get("/api/connectors", headers=admin).json()}
    neo4j = client.get("/api/connectors/neo4j", headers=admin).json()
    unknown = client.post("/api/connections", json={"name": "x1", "kind": "nosuch", "config": {}}, headers=admin)

    assert {"neo4j", "tinkergraph"} <= listed.keys()
    assert (listed["neo4j"]["title"], listed["neo4j"]["protocol"], listed["neo4j"]["connections"]) == (
        "Neo4j",
        "cypher",
        1,
    )
    assert "config_schema" not in listed["neo4j"]
    assert neo4j["secret_fields"] == ["password"] and "uri" in neo4j["config_schema"]["properties"]
    assert unknown.status_code == 422


def test_a_secret_is_stored_encrypted_and_never_returned(
    client: TestClient, add_user: Callable[..., Account], database_url: str
) -> None:
    admin = _bearer(client, add_user("grace"))
    ada = _bearer(client, add_user("ada"))
    body = {"name": "people", "kind": "neo4j", "config": NEO4J}

    created = client.post("/api/connections", json=body, headers=admin)
    same_name = client.post("/api/connections", json=body, headers=ada)  # a name is unique per owner
    schema = client.get(f"/api/connections/{created.json()['id']}/schema", headers=ada)
    listed = client.get("/api/connections", headers=ada).json()

    assert created.status_code == 201
    assert created.json()["has_secrets"] is True
    assert "password" not in created.json()["config"]
    assert same_name.status_code == 201 and same_name.json()["id"] != created.json()["id"]
    assert schema.status_code == 404  # another person's connection is not found
    assert [c["id"] for c in listed] == [same_name.json()["id"]]

    async def stored() -> bytes:
        url = make_url(database_url)
        conn = await asyncpg.connect(
            host=url.host, port=url.port, user=url.username, password=url.password, database=url.database
        )
        try:
            return await conn.fetchval("SELECT secrets FROM connections WHERE name = 'people'")
        finally:
            await conn.close()

    assert b"testpassword" not in asyncio.run(stored())


def test_a_read_only_connection_starts_with_every_write_tool_off(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    admin = _bearer(client, add_user("grace"))
    plain = client.post("/api/connections", json={"name": "plain", "kind": "neo4j", "config": NEO4J}, headers=admin)
    locked = client.post(
        "/api/connections", json={"name": "locked", "kind": "neo4j", "config": NEO4J, "read_only": True}, headers=admin
    )
    tools = client.get(f"/api/connections/{locked.json()['id']}/tools", headers=admin).json()["tools"]
    flipped = client.patch(
        f"/api/connections/{locked.json()['id']}/tools", json={"access": {"create_records": True}}, headers=admin
    )

    assert (plain.json()["read_only"], locked.json()["read_only"]) == (False, True)
    assert {t["name"]: t["on"] for t in tools if t["kind"] != "read"} == {
        "create_records": False,
        "update_records": False,
        "delete_records": False,
    }
    assert all(t["on"] for t in tools if t["kind"] == "read")  # reading still works
    listed = {c["name"]: c["read_only"] for c in client.get("/api/connections", headers=admin).json()}
    assert flipped.status_code == 200
    assert listed == {"plain": False, "locked": False}  # one write tool back on: no longer read only


def test_check_reports_reachable_and_unreachable_sources(client: TestClient, add_user: Callable[..., Account]) -> None:
    admin = _bearer(client, add_user("grace"))
    saved = client.post(
        "/api/connections", json={"name": "people", "kind": "neo4j", "config": NEO4J}, headers=admin
    ).json()

    reachable = client.post(f"/api/connections/{saved['id']}/check", headers=admin).json()
    unreachable = client.post(
        "/api/connectors/neo4j/check", json={**NEO4J, "uri": "bolt://127.0.0.1:1"}, headers=admin
    ).json()

    assert reachable["ok"] is True
    assert reachable["version"].startswith("Neo4j/")
    assert unreachable["ok"] is False
    assert unreachable["error"]
    [listed] = client.get("/api/connections", headers=admin).json()
    assert listed["last_check"]["ok"] is True and listed["last_check"]["checked_at"]
    assert listed["address"] == NEO4J["uri"]


@pytest.mark.parametrize(
    ("kind", "config", "graph"),
    [
        ("neo4j", NEO4J, "neo4j_graph"),
        ("memgraph", MEMGRAPH, "memgraph_graph"),
        ("tinkergraph", GREMLIN, "gremlin_graph"),
        ("arcadedb", ARCADEDB, "arcadedb_graph"),
        ("janusgraph", JANUSGRAPH, "janusgraph_graph"),
    ],
)
def test_schema_sample_and_neighbours(
    kind: str,
    config: dict[str, Any],
    graph: str,
    request: pytest.FixtureRequest,
    client: TestClient,
    add_user: Callable[..., Account],
) -> None:
    request.getfixturevalue(graph)
    admin = _bearer(client, add_user("grace"))
    connection = client.post(
        "/api/connections", json={"name": "people", "kind": kind, "config": config}, headers=admin
    ).json()
    base = f"/api/connections/{connection['id']}"

    schema = client.get(f"{base}/schema", headers=admin).json()
    people = client.get(f"{base}/nodes", params={"label": "Person"}, headers=admin).json()
    grace = next(p for p in people if p["properties"]["name"] == "Grace")
    around = client.get(f"{base}/nodes/{quote(grace['id'], safe='')}/neighbours", headers=admin).json()

    assert {(label["name"], label["count"]) for label in schema["node_labels"]} == {("City", 1), ("Person", 2)}
    assert {t["name"]: t["properties"] for t in schema["relationship_types"]} == {"KNOWS": ["since"], "LIVES_IN": []}
    assert sorted(p["properties"]["name"] for p in people) == ["Ada", "Grace"]
    assert sorted(n["properties"]["name"] for n in around["nodes"]) == ["Ada", "Grace", "London"]
    assert sorted(e["type"] for e in around["edges"]) == ["KNOWS", "LIVES_IN"]


@pytest.mark.usefixtures("neo4j_graph", "gremlin_graph")
def test_an_owner_lists_a_graphs_indexes_where_its_database_manages_them(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    admin = _bearer(client, add_user("grace"))
    other = _bearer(client, add_user("ada"))
    ids = {
        kind: client.post(
            "/api/connections", json={"name": kind, "kind": kind, "config": config}, headers=admin
        ).json()["id"]
        for kind, config in (("neo4j", NEO4J), ("tinkergraph", GREMLIN))
    }

    listed = client.get(f"/api/connections/{ids['neo4j']}/indexes", headers=admin)
    by_other = client.get(f"/api/connections/{ids['neo4j']}/indexes", headers=other)
    unmanaged = client.get(f"/api/connections/{ids['tinkergraph']}/indexes", headers=admin)

    assert (listed.status_code, listed.json()) == (200, [])
    assert (by_other.status_code, unmanaged.status_code) == (404, 422)


def test_a_graph_is_over_a_graph_database_the_list_narrows_by_category_and_free_and_it_is_its_owners(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    owner = _bearer(client, add_user("grace"))
    other = _bearer(client, add_user("ada"))
    db = client.post(
        "/api/connections", json={"name": "people", "kind": "neo4j", "config": NEO4J}, headers=owner
    ).json()
    llm = client.post(
        "/api/connections",
        json={"name": "local-llm", "kind": "ollama", "config": {"url": "http://localhost:11434"}},
        headers=owner,
    ).json()

    by_category = client.get("/api/connections?category=graph-database", headers=owner).json()
    free_before = client.get("/api/connections?free=true&category=graph-database", headers=owner).json()
    not_a_database = client.post("/api/graphs", json={"name": "bad", "connection_id": llm["id"]}, headers=owner)
    by_other = client.post("/api/graphs", json={"name": "nope", "connection_id": db["id"]}, headers=other)
    created = client.post("/api/graphs", json={"name": "people", "connection_id": db["id"]}, headers=owner)
    free_after = client.get("/api/connections?free=true&category=graph-database", headers=owner).json()
    seen_by_other = client.get("/api/graphs/people", headers=other)
    renamed_by_other = client.patch("/api/graphs/people", json={"name": "ppl"}, headers=other)
    deleted_by_other = client.delete("/api/graphs/people", headers=other)

    assert [c["name"] for c in by_category] == ["people"] and by_category[0]["category"] == "graph-database"
    assert [c["name"] for c in free_before] == ["people"]
    assert (not_a_database.status_code, not_a_database.json()["code"]) == (422, "graph.not_graph_database")
    assert by_other.status_code == 404  # another person's connection is not found
    assert created.status_code == 201
    assert free_after == []
    assert (seen_by_other.status_code, renamed_by_other.status_code, deleted_by_other.status_code) == (404, 404, 404)
    assert client.get("/api/graphs", headers=other).json() == []
    assert [g["name"] for g in client.get("/api/graphs", headers=owner).json()] == ["people"]


def test_a_graph_carries_its_connector_check_database_figures_and_policies(
    client: TestClient, add_user: Callable[..., Account], neo4j_graph: None
) -> None:
    owner = _bearer(client, add_user("grace"))
    db = client.post(
        "/api/connections", json={"name": "people", "kind": "neo4j", "config": NEO4J}, headers=owner
    ).json()
    client.post("/api/graphs", json={"name": "people", "connection_id": db["id"]}, headers=owner)

    before = client.get("/api/graphs/people", headers=owner).json()
    assert client.post(f"/api/connections/{db['id']}/check", headers=owner).json()["ok"] is True
    after = client.get("/api/graphs/people", headers=owner).json()
    [listed] = client.get("/api/graphs", headers=owner).json()

    assert before["connector_title"] == "Neo4j"
    assert before["policies"] == 1  # the built-in covers every Graph
    assert (before["drafts"], before["staged"]) == (0, 0)  # no draft open: nothing staged
    assert (before["last_check"], before["database_nodes"], before["database_edges"]) == (None, None, None)
    assert before["database_read_at"] is None
    assert after["last_check"]["ok"] is True and after["last_check"]["checked_at"]
    assert (after["database_nodes"], after["database_edges"]) == (3, 2)
    assert after["database_read_at"]
    assert listed == after
