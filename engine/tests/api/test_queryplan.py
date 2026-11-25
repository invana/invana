"""QueryPlans through the API, on all five test graph databases.

The same small graph is loaded into each (``docker compose --profile test up -d``):
two ports with a route between them, each with the date it opened, and two hubs
with their coordinates, one serving a port. Two models are drafted from it,
Ports and Hubs, joined by an anchor (``code = iata``) and a relationship stitch
(``SERVES``). One plan crosses both, and must return the same types and
properties everywhere; so must a World's window and box, through a plan and a
raw read. Cypher stores the dates natively, Gremlin as ISO text.
"""

import os
from collections.abc import Callable, Iterator
from typing import Any
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient
from gremlin_python.driver.driver_remote_connection import DriverRemoteConnection
from gremlin_python.process.anonymous_traversal import traversal
from gremlin_python.process.graph_traversal import __
from neo4j import GraphDatabase

from invana.backend.access.roles import Role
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
CYPHER_LOAD = (
    "CREATE (lhr:Port {code: 'LHR', opened: date('1946-05-31')})-[:ROUTE]->"
    "(:Port {code: 'JFK', opened: date('1948-07-01')}), "
    "(lhr)-[:SERVES]->(:Hub {iata: 'LHR', lat: 51.47, lon: -0.45}), (:Hub {iata: 'JFK', lat: 40.64, lon: -73.78})"
)
PORTS = (("LHR", "1946-05-31"), ("JFK", "1948-07-01"))
HUBS = (("LHR", 51.47, -0.45), ("JFK", 40.64, -73.78))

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
        for code, opened in PORTS:  # constant: some servers' ids cannot be read
            g.add_v("Port").property("code", code).property("opened", opened).constant(1).next()
        for iata, lat, lon in HUBS:
            g.add_v("Hub").property("iata", iata).property("lat", lat).property("lon", lon).constant(1).next()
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
        if name == "Hubs":  # a Hub is placed by its lat and lon, which a World's box reads
            hub = client.get(f"{graph}/models/Hubs", headers=admin).json()["draft_version"]["node_types"][0]
            geo = {"geo": {"lat": "lat", "lon": "lon"}}
            placed = client.patch(f"{graph}/models/Hubs/draft/node-types/{hub['key']}", json=geo, headers=admin)
            assert placed.status_code == 200, placed.text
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
    keys = {n["id"]: n["properties"].get("code") or n["properties"].get("iata") for n in result["nodes"]}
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
        would = [
            client.get(f"{graph}/guardrails/matches", params={"target": t}, headers=admin).json()
            for t in ("*.code", "Ports.Port.name", "nope")
        ]

        assert (hidden.status_code, hidden.json()["code"]) == (422, "plan.out_of_world")
        assert {n["properties"].get("iata") for n in masked["nodes"] if n["type"] == "Hubs.Hub"} == {"•••"}
        assert (guarded.status_code, guarded.json()["code"]) == (422, "plan.guarded")
        assert (no_target.status_code, no_target.json()["code"]) == (422, "guardrail.invalid")
        assert (injected.status_code, injected.json()["nodes"]) == (200, [])
        assert [r["status"] for r in log["runs"]] == ["ok", "refused", "ok", "refused"]
        assert "JFK" not in str(log) and "1=1" not in str(log)
        assert sum(s["runs"] for s in log["shapes"]) == 4
        assert (would[0]["matches"], would[0]["problem"]) == (["Ports.Port.code"], None)
        assert would[1]["matches"] == [] and "matches no property" in would[1]["problem"]
        assert "is not Model.Type.property" in would[2]["problem"]


EARLY_EUROPE = {
    "name": "early-europe",
    "models": ["Ports", "Hubs"],
    "fields": [
        {"model": "Ports", "type": "Port", "field": "time", "property": "opened"},
    ],
    "window_from": "1940-01-01T00:00:00Z",
    "window_to": "1947-12-31T23:59:59Z",
    "bbox": [35, -15, 60, 30],
}


@pytest.mark.parametrize("kind", list(DATABASES))
def test_a_worlds_window_and_box_keep_the_same_nodes_everywhere_through_a_plan_and_a_raw_read(
    client: TestClient, admin: dict[str, str], kind: str
) -> None:
    for graph in _stitched(client, admin, kind):
        created = client.post(f"{graph}/worlds", json=EARLY_EUROPE, headers=admin)
        ports = client.get(f"{graph}/nodes", params={"type": "Ports.Port", "world": "early-europe"}, headers=admin)
        hubs = client.get(f"{graph}/nodes", params={"type": "Hubs.Hub", "world": "early-europe"}, headers=admin)
        every = client.get(f"{graph}/nodes", params={"type": "Ports.Port"}, headers=admin).json()["nodes"]
        ids = {n["properties"]["code"]: n["id"] for n in every}
        around = client.get(
            f"{graph}/nodes/{quote(ids['LHR'], safe='')}/neighbours", params={"world": "early-europe"}, headers=admin
        )
        outside = client.get(
            f"{graph}/nodes/{quote(ids['JFK'], safe='')}/neighbours", params={"world": "early-europe"}, headers=admin
        )
        planned = client.post(
            f"{graph}/query",
            json={
                "world": "early-europe",
                "start": {"type": "Ports.Port"},
                "steps": [{"via": "Ports.ROUTE", "direction": "both", "to": "Ports.Port"}],
            },
            headers=admin,
        )
        served = client.post(
            f"{graph}/query",
            json={
                "world": "early-europe",
                "start": {"type": "Ports.Port"},
                "steps": [{"via": "SERVES", "to": "Hubs.Hub"}],
            },
            headers=admin,
        )

        assert created.status_code == 201, created.text
        assert {f["type"]: f["fields"] for f in created.json()["filters"]}["Ports.Port"] == {"time": "opened"}
        assert [n["properties"]["code"] for n in ports.json()["nodes"]] == ["LHR"], ports.text
        assert [n["properties"]["iata"] for n in hubs.json()["nodes"]] == ["LHR"], hubs.text
        assert _found(around.json()) == (
            {("Ports.Port", "LHR"), ("Hubs.Hub", "LHR")},
            {("SERVES", "LHR", "LHR")},
        ), around.text
        assert outside.status_code == 404
        assert planned.json()["nodes"] == [], planned.text
        assert _found(served.json())[0] == {("Ports.Port", "LHR"), ("Hubs.Hub", "LHR")}, served.text


def test_a_geo_under_never_leaves_goes_unfiltered_a_dropped_field_and_a_members_raw_read_are_refused(
    client: TestClient, admin: dict[str, str], add_user: Callable[..., Account]
) -> None:
    analyst = _bearer(client, add_user("ada"))
    for graph in _stitched(client, admin, "neo4j"):
        client.post(
            f"{graph}/guardrails",
            json={"name": "where", "rule": "never_leaves", "target": "Hubs.Hub.lat"},
            headers=admin,
        )
        guarded = client.post(f"{graph}/worlds", json=EARLY_EUROPE, headers=admin)
        hubs = client.get(f"{graph}/nodes", params={"type": "Hubs.Hub", "world": "early-europe"}, headers=admin)
        dated = {**EARLY_EUROPE, "name": "dated", "bbox": None}
        client.post(f"{graph}/worlds", json=dated, headers=admin)
        client.post(f"{graph}/query", json={"world": "dated", "start": {"type": "Ports.Port"}}, headers=admin)
        client.post(f"{graph}/models/Ports/draft", headers=admin)
        port = client.get(f"{graph}/models/Ports", headers=admin).json()["draft_version"]["node_types"][0]
        kept = [p for p in port["properties"] if p["name"] != "opened"]
        client.patch(f"{graph}/models/Ports/draft/node-types/{port['key']}", json={"properties": kept}, headers=admin)
        warned = client.get(f"{graph}/models/Ports/draft/check", headers=admin).json()["prechecks"]
        client.post(f"{graph}/models/Ports/publish", json={}, headers=admin)
        broken = client.get(f"{graph}/nodes", params={"type": "Ports.Port", "world": "dated"}, headers=admin)
        refused = client.post(f"{graph}/query", json={"world": "dated", "start": {"type": "Ports.Port"}}, headers=admin)
        connection = client.get(graph, headers=admin).json()["connection_id"]
        raw = client.get(f"/api/connections/{connection}/nodes", params={"label": "Port"}, headers=analyst)
        runs = client.get(f"{graph}/query-runs", headers=admin).json()["runs"]
        events = client.get("/api/access/events", params={"action": "world_changed"}, headers=admin).json()["events"]

        assert guarded.status_code == 201, guarded.text
        assert len(hubs.json()["nodes"]) == 2, hubs.text  # the box cannot read a lat that never leaves
        assert [w["rule"] for w in warned if w["rule"] == "world"] == ["world", "world"]  # both Worlds read opened
        assert (broken.status_code, broken.json()["code"]) == (422, "world.invalid")
        assert (refused.status_code, refused.json()["code"]) == (422, "plan.out_of_world")
        assert raw.status_code == 403
        assert runs[-1]["world_hash"]
        assert sorted(e["detail"]["name"] for e in events) == ["dated", "early-europe"]


def test_an_analyst_reads_only_in_a_world_granted_to_them_and_narrowing_the_default_world_refuses_its_reads(
    client: TestClient, admin: dict[str, str], add_user: Callable[..., Account]
) -> None:
    ada, bob = _bearer(client, add_user("ada")), _bearer(client, add_user("bob"))
    moira = _bearer(client, add_user("moira", role=Role.MODELLER))
    start = {"start": {"type": "Ports.Port"}}
    for graph in _stitched(client, admin, "neo4j"):
        ports = client.post(f"{graph}/worlds", json={"name": "ports", "models": ["Ports"]}, headers=admin).json()
        in_ports = {**start, "world": "ports"}
        by_admin = client.post(f"{graph}/query", json=in_ports, headers=admin)
        refused = [
            client.post(f"{graph}/query", json=in_ports, headers=ada),
            client.post(f"{graph}/query/explain", json=in_ports, headers=ada),
            client.get(f"{graph}/nodes", params={"type": "Ports.Port", "world": "ports"}, headers=ada),
            client.get(f"{graph}/worlds/ports", headers=ada),
        ]
        listed_before = client.get(f"{graph}/worlds", headers=ada).json()
        client.put(f"{graph}/worlds/ports/access", json={"users": ["bob"]}, headers=admin)
        by_user = client.post(f"{graph}/query", json=in_ports, headers=bob)
        still = client.post(f"{graph}/query", json=in_ports, headers=ada)
        client.put(f"{graph}/worlds/ports/access", json={"roles": ["analyst"]}, headers=admin)
        by_role = client.post(f"{graph}/query", json=in_ports, headers=ada)
        client.put(f"{graph}/worlds/default/access", json={"roles": ["modeller"]}, headers=admin)
        narrowed = client.post(f"{graph}/query", json=start, headers=ada)
        by_modeller = client.post(f"{graph}/query", json=start, headers=moira)
        listed_after = client.get(f"{graph}/worlds", headers=ada).json()
        runs = client.get(f"{graph}/query-runs", headers=ada).json()["runs"]
        denied = client.get("/api/access/events", params={"action": "access_denied"}, headers=admin).json()["events"]

        assert by_admin.status_code == 200, by_admin.text
        assert [(r.status_code, r.json()["code"]) for r in refused] == [(403, "world.denied")] * 4
        assert listed_before == {"worlds": [], "can_use_default": True, "default_access": None}
        assert (by_user.status_code, still.status_code, by_role.status_code) == (200, 403, 200)
        assert (narrowed.status_code, narrowed.json()["code"], by_modeller.status_code) == (403, "world.denied", 200)
        assert [w["name"] for w in listed_after["worlds"]] == ["ports"] and listed_after["can_use_default"] is False
        assert listed_after["worlds"][0]["access"] is None
        assert {r["world_id"] for r in runs} == {ports["id"]}
        assert (denied[0]["world_id"], denied[0]["detail"]) == (
            None,
            {"code": "world.denied", "graph": "plan-neo4j"},
        )
        assert {e["world_id"] for e in denied} == {ports["id"], None} and len(denied) == 6


@pytest.mark.parametrize("kind", list(DATABASES))
def test_a_plan_over_a_parent_reads_its_subtypes_everywhere_and_hiding_the_parent_hides_them(
    client: TestClient, admin: dict[str, str], kind: str
) -> None:
    _load(kind, DATABASES[kind])
    graph = _graph(client, admin, kind, DATABASES[kind], name=f"places-{kind}")
    draft = f"{graph}/models/Places/draft/node-types"
    client.post(f"{graph}/models", json={"name": "Places"}, headers=admin)
    client.post(draft, json={"name": "Place", "abstract": True}, headers=admin)
    for name, key in (("Port", "code"), ("Hub", "iata")):
        typed = {"name": name, "extends": "Place", "properties": [{"name": key, "key": True}]}
        assert client.post(draft, json=typed, headers=admin).status_code == 201
    published = client.post(f"{graph}/models/Places/publish", json={}, headers=admin)
    hidden = {"name": "no-places", "models": ["Places"], "hidden": [{"model": "Places", "type": "Place"}]}
    client.post(f"{graph}/worlds", json=hidden, headers=admin)
    try:
        ran = client.post(f"{graph}/query", json={"start": {"type": "Places.Place"}}, headers=admin)
        port_in_hidden = {"start": {"type": "Places.Port"}, "world": "no-places"}
        refused = client.post(f"{graph}/query", json=port_in_hidden, headers=admin)

        assert published.status_code == 200, published.text
        assert ran.status_code == 200, ran.text
        assert _found(ran.json())[0] == {
            ("Places.Port", "LHR"), ("Places.Port", "JFK"), ("Places.Hub", "LHR"), ("Places.Hub", "JFK")
        }  # fmt: skip
        assert (refused.status_code, refused.json()["code"]) == (422, "plan.out_of_world")
    finally:
        _load(kind, DATABASES[kind], wipe_only=True)


TYPED = (  # PLAN, typed
    "MATCH (a:Port {code: 'JFK'})<-[:ROUTE]-(b:Port)\n      -[:SERVES]->(h:Hub)-[:anchor]-(c:Port)\nRETURN a, b, h, c"
)


def _parse(client: TestClient, graph: str, admin: dict[str, str], text: str, world: str | None = None) -> Any:
    parsed = client.post(
        f"{graph}/query/parse", json={"language": "cypher", "text": text, "world": world}, headers=admin
    )
    assert parsed.status_code == 200, parsed.text
    return parsed.json()


def test_typed_cypher_reads_into_the_builders_plan_and_runs_to_its_result(
    client: TestClient, admin: dict[str, str]
) -> None:
    for graph in _stitched(client, admin, "neo4j"):
        parsed = _parse(client, graph, admin, TYPED)
        typed = client.post(f"{graph}/query", json=parsed["plan"], headers=admin)
        built = client.post(f"{graph}/query", json=PLAN, headers=admin)

        assert parsed["issues"] == []
        assert parsed["plan"]["start"] == PLAN["start"]
        assert [(s["via"], s["direction"], s["to"]) for s in parsed["plan"]["steps"]] == [
            ("Ports.ROUTE", "in", "Ports.Port"),
            ("SERVES", "out", "Hubs.Hub"),
            ("anchor", "both", "Ports.Port"),
        ]
        assert _found(typed.json()) == _found(built.json())


def test_typed_text_names_a_hidden_type_a_guarded_filter_and_an_unsupported_clause_on_their_lines_and_writes_nothing(
    client: TestClient, admin: dict[str, str]
) -> None:
    for graph in _stitched(client, admin, "neo4j"):
        client.post(f"{graph}/worlds", json={"name": "ports", "models": ["Ports"]}, headers=admin)
        write = _parse(client, graph, admin, "CREATE (x:Port {code: 'ZZZ'})\nRETURN x")
        client.post(
            f"{graph}/guardrails", json={"name": "codes", "rule": "never_leaves", "target": "*.code"}, headers=admin
        )
        text = "MATCH (p:Port)-[:SERVES]->(h:Hub)\nWHERE p.code = 'LHR'\nRETURN p.code ORDER BY p.opened"
        parsed = _parse(client, graph, admin, text, world="ports")
        ports = client.post(f"{graph}/query", json={"start": {"type": "Ports.Port"}}, headers=admin).json()

        assert parsed["plan"] is None
        assert {(i["code"], i["line"]) for i in parsed["issues"]} == {
            ("plan.out_of_world", 1),
            ("plan.guarded", 2),
            ("plan.guarded", 3),  # the returned code
            ("plan.unsupported", 3),
        }
        assert write["plan"] is None
        assert (write["issues"][0]["code"], write["issues"][0]["line"]) == ("plan.unsupported", 1)
        assert len(ports["nodes"]) == 2  # no ZZZ


def test_a_bare_name_two_seen_models_hold_is_ambiguous_and_the_backticked_name_reads(
    client: TestClient, admin: dict[str, str]
) -> None:
    for graph in _stitched(client, admin, "neo4j"):
        drafted = client.post(
            f"{graph}/models/draft-from-data", json={"name": "Docks", "labels": ["Port"]}, headers=admin
        )
        assert drafted.status_code == 201, drafted.text
        published = client.post(f"{graph}/models/Docks/publish", json={}, headers=admin)
        assert published.status_code == 200, published.text
        bare = _parse(client, graph, admin, "MATCH (p:Port)\nRETURN p")
        named = _parse(client, graph, admin, "MATCH (p:`Docks.Port`)\nRETURN p")

        assert bare["plan"] is None
        assert [(i["code"], i["line"], i["column"]) for i in bare["issues"]] == [("plan.ambiguous_type", 1, 10)]
        assert "Docks and Ports" in bare["issues"][0]["message"]
        assert (named["issues"], named["plan"]["start"]["type"]) == ([], "Docks.Port")


GREMLIN_TYPED = (  # PLAN, typed as a traversal; SERVES reaches Hub without a hasLabel
    "g.V().hasLabel('Port').has('code', 'JFK')\n"
    "  .in('ROUTE').hasLabel('Port')\n"
    "  .out('SERVES')\n"
    "  .both('anchor').hasLabel('Port')\n"
    "  .path()"
)


def test_typed_gremlin_reads_into_the_same_plan_as_its_cypher_twin_and_asks_for_a_type_it_cannot_infer(
    client: TestClient, admin: dict[str, str]
) -> None:
    for graph in _stitched(client, admin, "neo4j"):
        cypher = _parse(client, graph, admin, TYPED)
        gremlin = client.post(
            f"{graph}/query/parse", json={"language": "gremlin", "text": GREMLIN_TYPED}, headers=admin
        ).json()
        unsure = client.post(
            f"{graph}/query/parse",
            json={"language": "gremlin", "text": "g.V().hasLabel('Hub')\n  .both('SERVES')"},
            headers=admin,
        ).json()

        assert gremlin == cypher and cypher["issues"] == []
        assert unsure["plan"] is None
        assert [(i["code"], i["line"], i["column"]) for i in unsure["issues"]] == [("plan.bad_step", 2, 9)]
        assert "hasLabel" in unsure["issues"][0]["message"]


def _node_id(client: TestClient, graph: str, admin: dict[str, str], type_: str, key: str, value: str) -> str:
    """The database id of the one node of ``type_`` whose ``key`` is ``value``, quoted for a path."""
    plan = {"start": {"type": type_, "where": [{"property": key, "op": "eq", "value": value}]}}
    found = client.post(f"{graph}/query", json=plan, headers=admin).json()["nodes"]
    return quote(found[0]["id"], safe="")


@pytest.mark.parametrize("kind", list(DATABASES))
def test_expand_counts_match_the_neighbours_read_along_each_row_and_a_node_outside_the_window_is_not_counted(
    client: TestClient, admin: dict[str, str], kind: str
) -> None:
    for graph in _stitched(client, admin, kind):
        node = f"{graph}/nodes/{_node_id(client, graph, admin, 'Ports.Port', 'code', 'LHR')}"
        rows = client.get(f"{node}/expand", headers=admin).json()
        along = [
            client.get(
                f"{node}/neighbours", params={"via": r["via"], "direction": r["direction"]}, headers=admin
            ).json()
            for r in rows
        ]
        first = client.get(f"{node}/neighbours", params={"limit": 1}, headers=admin).json()
        second = client.get(f"{node}/neighbours", params={"limit": 1, "after": 1}, headers=admin).json()
        client.post(f"{graph}/worlds", json=EARLY_EUROPE, headers=admin)
        early = client.get(f"{node}/expand", params={"world": "early-europe"}, headers=admin).json()
        unknown = client.get(f"{node}/neighbours", params={"via": "Ports.NOPE"}, headers=admin)

        assert [(r["via"], r["direction"], r["to"], r["stitch"], r["count"]) for r in rows] == [
            ("Ports.ROUTE", "out", "Ports.Port", False, 1),
            ("SERVES", "out", "Hubs.Hub", True, 1),
        ]
        assert [len(a["edges"]) for a in along] == [r["count"] for r in rows]
        assert [{n["type"] for n in a["nodes"]} for a in along] == [{"Ports.Port"}, {"Ports.Port", "Hubs.Hub"}]
        assert (len(first["edges"]), first["next"], len(second["edges"]), second["next"]) == (1, 1, 1, None)
        assert first["edges"][0]["id"] != second["edges"][0]["id"]
        assert [(r["via"], r["count"]) for r in early] == [("SERVES", 1)]  # JFK opened in 1948, after the window
        assert unknown.status_code == 404


@pytest.mark.parametrize("kind", ["neo4j", "tinkergraph"])
def test_a_run_names_the_worlds_lines_and_params_explain_advises_an_index_and_mine_keeps_ones_own_runs(
    client: TestClient, admin: dict[str, str], add_user: Callable[..., Account], kind: str
) -> None:
    other = _bearer(client, add_user("ada", role=Role.ADMIN))
    for graph in _stitched(client, admin, kind):
        client.post(f"{graph}/worlds", json=EARLY_EUROPE, headers=admin)
        plan = {
            "world": "early-europe",
            "start": {"type": "Hubs.Hub", "where": [{"property": "lat", "op": "gt", "value": 10}]},
        }
        ran = client.post(f"{graph}/query", json=plan, headers=admin).json()
        explained = client.post(f"{graph}/query/explain", json=plan, headers=admin).json()
        client.post(f"{graph}/query", json=plan, headers=other)
        mine = client.get(f"{graph}/query-runs", params={"mine": True}, headers=admin).json()
        everyone = client.get(f"{graph}/query-runs", headers=admin).json()

        compiled = ran["compiled"]
        lines = compiled["text"].split("\n")
        world = [p["name"] for p in compiled["params"] if p["source"] == "world"]
        assert compiled["world_lines"] and world
        assert all(any(f"${name}" in lines[i - 1] for i in compiled["world_lines"]) for name in world)
        assert 10 in [p["value"] for p in compiled["params"] if p["source"] == "filter"]
        assert explained["plan"]["advice"] == [{"model": "Hubs", "type": "Hub", "property": "lat", "index": "range"}]
        assert (len(mine["runs"]), len(everyone["runs"])) == (1, 2)
