"""QueryPlans through the API, on all five test graph databases.

The same small graph is loaded into each (``docker compose --profile test up -d``):
two ports with a route between them and a hub serving one. Two models are
drafted from it, Ports and Hubs, joined by an anchor (``code = iata``) and a
relationship stitch (``SERVES``). One plan crosses both, and must return the same
types and properties everywhere.
"""

import os
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from gremlin_python.driver.driver_remote_connection import DriverRemoteConnection
from gremlin_python.process.anonymous_traversal import traversal
from gremlin_python.process.graph_traversal import __
from neo4j import GraphDatabase

from invana.backend.access.identity.models import Role
from tests.api.test_ontology import GREMLIN, NEO4J, _bearer, _graph
from tests.conftest import Account

MEMGRAPH = {"uri": os.environ.get("INVANA_TEST_MEMGRAPH_URI", "bolt://localhost:7689"), "username": "", "password": ""}
JANUSGRAPH = {"url": os.environ.get("INVANA_TEST_JANUSGRAPH_URL", "ws://localhost:8185/gremlin")}
ARCADEDB = {
    "url": os.environ.get("INVANA_TEST_ARCADEDB_URL", "ws://localhost:8184/gremlin"),
    "username": "root",
    "password": "testpassword",
    "http_url": os.environ.get("INVANA_TEST_ARCADEDB_HTTP", "http://localhost:2481"),
}
DATABASES: dict[str, dict[str, Any]] = {
    "neo4j": NEO4J,
    "memgraph": MEMGRAPH,
    "tinkergraph": GREMLIN,
    "janusgraph": JANUSGRAPH,
    "arcadedb": ARCADEDB,
}
CYPHER_LOAD = "CREATE (lhr:Port {code: 'LHR'})-[:ROUTE]->(:Port {code: 'JFK'}), (lhr)-[:SERVES]->(:Hub {iata: 'LHR'})"

# JFK ← ROUTE ← LHR → SERVES → Hub LHR ≡ (anchor) Port LHR
PLAN = {
    "start": {"type": "Ports.Port", "where": [{"property": "code", "op": "eq", "value": "JFK"}]},
    "steps": [
        {"via": "Ports.ROUTE", "direction": "in", "to": "Ports.Port"},
        {"via": "SERVES", "to": "Hubs.Hub"},
        {"via": "anchor", "to": "Ports.Port"},
    ],
}


def _load(kind: str, config: dict[str, Any], *, wipe_only: bool = False) -> None:
    """Empty the test database and, unless ``wipe_only``, load the graph above."""
    if kind in ("neo4j", "memgraph"):
        auth = (config.get("username") or "neo4j", config["password"]) if config["password"] else None
        with GraphDatabase.driver(config["uri"], auth=auth) as driver:
            driver.execute_query("MATCH (n) DETACH DELETE n")
            if kind == "neo4j":  # publish's constraints, which keep their labels listed
                for record in driver.execute_query("SHOW CONSTRAINTS YIELD name").records:
                    driver.execute_query(f"DROP CONSTRAINT `{record['name']}` IF EXISTS")
            if not wipe_only:
                driver.execute_query(CYPHER_LOAD)
        return
    connection = DriverRemoteConnection(
        config["url"], "g", username=config.get("username", ""), password=config.get("password", "")
    )
    try:
        g = traversal().with_(connection)
        g.V().drop().to_list()
        if wipe_only:
            return
        for label, key, value in (("Port", "code", "LHR"), ("Port", "code", "JFK"), ("Hub", "iata", "LHR")):
            g.add_v(label).property(key, value).constant(1).next()  # constant: some servers' ids cannot be read
        for edge, target in (
            ("ROUTE", __.V().has("Port", "code", "JFK")),
            ("SERVES", __.V().has("Hub", "iata", "LHR")),
        ):
            g.V().has("Port", "code", "LHR").add_e(edge).to(target).constant(1).next()
    finally:
        connection.close()


@pytest.fixture
def admin(client: TestClient, add_user: Callable[..., Account]) -> dict[str, str]:
    return _bearer(client, add_user("grace", role=Role.ADMIN))


def _stitched(client: TestClient, admin: dict[str, str], kind: str) -> Iterator[str]:
    """Ports and Hubs drafted from the data in ``kind``'s test database, published, and stitched both ways."""
    _load(kind, DATABASES[kind])
    graph = _graph(client, admin, kind, DATABASES[kind], name=f"plan-{kind}")
    for name, label in (("Ports", "Port"), ("Hubs", "Hub")):
        drafted = client.post(f"{graph}/models/draft-from-data", json={"name": name, "labels": [label]}, headers=admin)
        assert drafted.status_code == 201, drafted.text
        published = client.post(f"{graph}/models/{name}/publish", json={}, headers=admin)
        assert published.status_code == 200, published.text
    for stitch in (
        {"kind": "anchor", "from_model": "Ports", "from_type": "Port", "from_property": "code"}
        | {"to_model": "Hubs", "to_type": "Hub", "to_property": "iata"},
        {"kind": "relationship", "from_model": "Ports", "from_type": "Port", "to_model": "Hubs", "to_type": "Hub"}
        | {"type": "SERVES"},
    ):
        declared = client.post(f"{graph}/stitches", json=stitch, headers=admin)
        assert declared.status_code == 201, declared.text
    try:
        yield graph
    finally:
        _load(kind, DATABASES[kind], wipe_only=True)


def _found(result: dict[str, Any]) -> tuple[set[tuple[str, str]], set[tuple[str, str, str]]]:
    """A result without database ids: nodes as (type, key value), edges as (type, source key, target key)."""
    keys = {n["id"]: next(iter(n["properties"].values())) for n in result["nodes"]}
    return (
        {(n["type"], keys[n["id"]]) for n in result["nodes"]},
        {(e["type"], keys[e["source"]], keys[e["target"]]) for e in result["edges"]},
    )


@pytest.mark.parametrize("kind", list(DATABASES))
def test_one_plan_across_an_anchor_and_a_relationship_stitch_finds_the_same_subgraph_everywhere(
    client: TestClient, admin: dict[str, str], kind: str
) -> None:
    for graph in _stitched(client, admin, kind):
        ran = client.post(f"{graph}/query", json=PLAN, headers=admin)
        explained = client.post(f"{graph}/query/explain", json=PLAN, headers=admin)

        assert ran.status_code == 200, ran.text
        assert _found(ran.json()) == (
            {("Ports.Port", "JFK"), ("Ports.Port", "LHR"), ("Hubs.Hub", "LHR")},
            {("Ports.ROUTE", "LHR", "JFK"), ("SERVES", "LHR", "LHR")},
        )
        assert "JFK" not in ran.json()["compiled"]["text"]
        assert explained.status_code == 200, explained.text
        assert explained.json()["plan"]["steps"]


def test_a_hidden_type_a_guarded_filter_and_an_injection_are_refused_or_kept_literal_and_runs_keep_no_values(
    client: TestClient, admin: dict[str, str]
) -> None:
    for graph in _stitched(client, admin, "neo4j"):
        client.post(f"{graph}/worlds", json={"name": "ports", "models": ["Ports"]}, headers=admin)
        client.post(
            f"{graph}/guardrails", json={"name": "iata", "rule": "masked", "target": "Hubs.Hub.iata"}, headers=admin
        )
        hidden = client.post(f"{graph}/query", json={**PLAN, "world": "ports"}, headers=admin)
        masked = client.post(f"{graph}/query", json=PLAN, headers=admin).json()
        client.post(
            f"{graph}/guardrails", json={"name": "codes", "rule": "never_leaves", "target": "*.code"}, headers=admin
        )
        guarded = client.post(f"{graph}/query", json=PLAN, headers=admin)
        no_target = client.post(
            f"{graph}/guardrails", json={"name": "x", "rule": "masked", "target": "Ports.Port.name"}, headers=admin
        )
        client.delete(
            f"{graph}/guardrails/{client.get(f'{graph}/guardrails', headers=admin).json()[0]['id']}", headers=admin
        )
        injected = client.post(
            f"{graph}/query",
            json={"start": {"type": "Hubs.Hub", "where": [{"property": "iata", "op": "eq", "value": "x' OR 1=1 //"}]}},
            headers=admin,
        )
        log = client.get(f"{graph}/query-runs", headers=admin).json()

        assert (hidden.status_code, hidden.json()["code"]) == (422, "plan.out_of_world")
        assert {n["properties"].get("iata") for n in masked["nodes"] if n["type"] == "Hubs.Hub"} == {"•••"}
        assert (guarded.status_code, guarded.json()["code"]) == (422, "plan.guarded")
        assert (no_target.status_code, no_target.json()["code"]) == (422, "guardrail.invalid")
        assert (injected.status_code, injected.json()["nodes"]) == (200, [])
        assert [r["status"] for r in log["runs"]] == ["ok", "refused", "ok", "refused"]
        assert "JFK" not in str(log) and "1=1" not in str(log)
        assert sum(s["runs"] for s in log["shapes"]) == 4
