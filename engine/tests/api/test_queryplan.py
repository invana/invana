"""QueryPlans through the API, on all five test graph databases.

The same small graph is loaded into each: two ports with a route of 3,451 miles between them, each with the date it
opened,
and two hubs with their coordinates, one serving a port. Two models are drafted from it,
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
    "CREATE (lhr:Port {code: 'LHR', opened: date('1946-05-31')})-[:ROUTE {miles: 3451}]->"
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
        route = g.V().has("Port", "code", "LHR").add_e("ROUTE").to(__.V().has("Port", "code", "JFK"))
        route.property("miles", 3451).constant(1).next()
        g.V().has("Port", "code", "LHR").add_e("SERVES").to(__.V().has("Hub", "iata", "LHR")).constant(1).next()
    finally:
        connection.close()


@pytest.fixture
def owner(client: TestClient, add_user: Callable[..., Account]) -> dict[str, str]:
    return _bearer(client, add_user("grace"))


def _stitched(client: TestClient, owner: dict[str, str], kind: str) -> Iterator[str]:
    """Ports and Hubs drafted from the data in ``kind``'s test database, published, and stitched both ways."""
    _load(kind, DATABASES[kind])
    graph = _graph(client, owner, kind, DATABASES[kind], name=f"plan-{kind}")
    for name, label in (("Ports", "Port"), ("Hubs", "Hub")):
        drafted = client.post(f"{graph}/models/draft-from-data", json={"name": name, "labels": [label]}, headers=owner)
        assert drafted.status_code == 201, drafted.text
        if name == "Ports":  # the data's edge properties are not drafted: a route's miles is declared
            route = client.get(f"{graph}/models/Ports", headers=owner).json()["draft_version"]["edge_types"][0]
            miles = {"properties": [{"name": "miles", "range": "int"}]}
            declared = client.patch(f"{graph}/models/Ports/draft/edge-types/{route['key']}", json=miles, headers=owner)
            assert declared.status_code == 200, declared.text
        if name == "Hubs":  # a Hub is placed by its lat and lon, which a World's box reads
            hub = client.get(f"{graph}/models/Hubs", headers=owner).json()["draft_version"]["node_types"][0]
            geo = {"geo": {"lat": "lat", "lon": "lon"}}
            placed = client.patch(f"{graph}/models/Hubs/draft/node-types/{hub['key']}", json=geo, headers=owner)
            assert placed.status_code == 200, placed.text
        published = client.post(f"{graph}/models/{name}/publish", json={"note": "test"}, headers=owner)
        assert published.status_code == 200, published.text
    for stitch in (
        {"kind": "anchor", "from_model": "Ports", "from_type": "Port", "from_property": "code"}
        | {"to_model": "Hubs", "to_type": "Hub", "to_property": "iata"},
        {"kind": "relationship", "from_model": "Ports", "from_type": "Port", "to_model": "Hubs", "to_type": "Hub"}
        | {"type": "SERVES"},
    ):
        declared = client.post(f"{graph}/stitches", json=stitch, headers=owner)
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
    client: TestClient, owner: dict[str, str], kind: str
) -> None:
    for graph in _stitched(client, owner, kind):
        ran = client.post(f"{graph}/query", json=PLAN, headers=owner)
        explained = client.post(f"{graph}/query/explain", json=PLAN, headers=owner)

        assert ran.status_code == 200, ran.text
        assert _found(ran.json()) == (
            {("Ports.Port", "JFK"), ("Ports.Port", "LHR"), ("Hubs.Hub", "LHR")},
            {("Ports.ROUTE", "LHR", "JFK"), ("SERVES", "LHR", "LHR")},
        )
        assert "JFK" not in ran.json()["compiled"]["text"]
        assert explained.status_code == 200, explained.text
        assert explained.json()["plan"]["steps"]


def test_a_hidden_type_and_an_injection_are_refused_or_kept_literal_and_runs_keep_no_values(
    client: TestClient, owner: dict[str, str]
) -> None:
    for graph in _stitched(client, owner, "neo4j"):
        client.post(f"{graph}/worlds", json={"name": "ports", "models": ["Ports"]}, headers=owner)
        hidden = client.post(f"{graph}/query", json={**PLAN, "world": "ports"}, headers=owner)
        ran = client.post(f"{graph}/query", json=PLAN, headers=owner)
        injected = client.post(
            f"{graph}/query",
            json={"start": {"type": "Hubs.Hub", "where": [{"property": "iata", "op": "eq", "value": "x' OR 1=1 //"}]}},
            headers=owner,
        )
        log = client.get(f"{graph}/query-runs", headers=owner).json()

        assert (hidden.status_code, hidden.json()["code"]) == (422, "plan.out_of_world")
        assert ran.status_code == 200, ran.text
        assert (injected.status_code, injected.json()["nodes"]) == (200, [])
        assert [r["status"] for r in log["runs"]] == ["ok", "ok", "refused"]
        assert "JFK" not in str(log) and "1=1" not in str(log)
        assert sum(s["runs"] for s in log["shapes"]) == 3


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
    client: TestClient, owner: dict[str, str], kind: str
) -> None:
    for graph in _stitched(client, owner, kind):
        created = client.post(f"{graph}/worlds", json=EARLY_EUROPE, headers=owner)
        ports = client.get(f"{graph}/nodes", params={"type": "Ports.Port", "world": "early-europe"}, headers=owner)
        hubs = client.get(f"{graph}/nodes", params={"type": "Hubs.Hub", "world": "early-europe"}, headers=owner)
        every = client.get(f"{graph}/nodes", params={"type": "Ports.Port"}, headers=owner).json()["nodes"]
        ids = {n["properties"]["code"]: n["id"] for n in every}
        around = client.get(
            f"{graph}/nodes/{quote(ids['LHR'], safe='')}/neighbours", params={"world": "early-europe"}, headers=owner
        )
        outside = client.get(
            f"{graph}/nodes/{quote(ids['JFK'], safe='')}/neighbours", params={"world": "early-europe"}, headers=owner
        )
        planned = client.post(
            f"{graph}/query",
            json={
                "world": "early-europe",
                "start": {"type": "Ports.Port"},
                "steps": [{"via": "Ports.ROUTE", "direction": "both", "to": "Ports.Port"}],
            },
            headers=owner,
        )
        served = client.post(
            f"{graph}/query",
            json={
                "world": "early-europe",
                "start": {"type": "Ports.Port"},
                "steps": [{"via": "SERVES", "to": "Hubs.Hub"}],
            },
            headers=owner,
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


def test_a_worlds_box_filters_by_geo_and_a_dropped_field_is_refused(
    client: TestClient, owner: dict[str, str], add_user: Callable[..., Account]
) -> None:
    for graph in _stitched(client, owner, "neo4j"):
        boxed = client.post(f"{graph}/worlds", json=EARLY_EUROPE, headers=owner)
        hubs = client.get(f"{graph}/nodes", params={"type": "Hubs.Hub", "world": "early-europe"}, headers=owner)
        dated = {**EARLY_EUROPE, "name": "dated", "bbox": None}
        client.post(f"{graph}/worlds", json=dated, headers=owner)
        client.post(f"{graph}/query", json={"world": "dated", "start": {"type": "Ports.Port"}}, headers=owner)
        client.post(f"{graph}/models/Ports/draft", headers=owner)
        port = client.get(f"{graph}/models/Ports", headers=owner).json()["draft_version"]["node_types"][0]
        kept = [p for p in port["properties"] if p["name"] != "opened"]
        client.patch(f"{graph}/models/Ports/draft/node-types/{port['key']}", json={"properties": kept}, headers=owner)
        warned = client.get(f"{graph}/models/Ports/draft/check", headers=owner).json()["prechecks"]
        client.post(f"{graph}/models/Ports/publish", json={"note": "test"}, headers=owner)
        broken = client.get(f"{graph}/nodes", params={"type": "Ports.Port", "world": "dated"}, headers=owner)
        refused = client.post(f"{graph}/query", json={"world": "dated", "start": {"type": "Ports.Port"}}, headers=owner)
        runs = client.get(f"{graph}/query-runs", headers=owner).json()["runs"]
        events = client.get("/api/access/audit", params={"action": "world_changed"}, headers=owner).json()["events"]

        assert boxed.status_code == 201, boxed.text
        assert [n["properties"]["iata"] for n in hubs.json()["nodes"]] == ["LHR"], hubs.text  # JFK is west of the box
        assert [w["rule"] for w in warned if w["rule"] == "world"] == ["world", "world"]  # both Worlds read opened
        assert (broken.status_code, broken.json()["code"]) == (422, "world.invalid")
        assert (refused.status_code, refused.json()["code"]) == (422, "plan.out_of_world")
        assert runs[-1]["world_hash"]
        assert sorted(e["detail"]["name"] for e in events) == ["dated", "early-europe"]


EUROPE = [35, -15, 60, 30]  # holds LHR's hub, not JFK's


def _draft_type(client: TestClient, graph: str, owner: dict[str, str], model: str, name: str) -> dict[str, Any]:
    """Node type ``name`` of ``model``'s draft, which is started if there is none."""
    client.post(f"{graph}/models/{model}/draft", headers=owner)
    types = client.get(f"{graph}/models/{model}", headers=owner).json()["draft_version"]["node_types"]
    return next(t for t in types if t["name"] == name)


def _change_type(client: TestClient, graph: str, owner: dict[str, str], model: str, key: str, change: dict) -> None:
    changed = client.patch(f"{graph}/models/{model}/draft/node-types/{key}", json=change, headers=owner)
    assert changed.status_code == 200, changed.text


def _publish(client: TestClient, graph: str, owner: dict[str, str], model: str) -> None:
    published = client.post(f"{graph}/models/{model}/publish", json={"note": "test"}, headers=owner)
    assert published.status_code == 200, published.text


def _read(client: TestClient, graph: str, owner: dict[str, str], type_: str, world: str | None = None) -> Any:
    params = {"type": type_} | ({"world": world} if world else {})
    return client.get(f"{graph}/nodes", params=params, headers=owner)


def _keys(response: Any) -> list[str]:
    assert response.status_code == 200, response.text
    return sorted(n["properties"].get("code") or n["properties"].get("iata") for n in response.json()["nodes"])


@pytest.mark.parametrize("dropped", ["place", "latitude"])
def test_a_draft_that_drops_the_place_a_worlds_area_is_read_from_warns_of_that_world_alone(
    client: TestClient, owner: dict[str, str], dropped: str
) -> None:
    for graph in _stitched(client, owner, "neo4j"):
        for world in (
            {"name": "europe", "models": ["Ports", "Hubs"], "bbox": EUROPE},
            {"name": "anywhere", "models": ["Ports", "Hubs"]},  # no area
            {"name": "docks", "models": ["Ports"], "bbox": EUROPE},  # an area, but no sight of Hubs
        ):
            assert client.post(f"{graph}/worlds", json=world, headers=owner).status_code == 201

        hub = _draft_type(client, graph, owner, "Hubs", "Hub")
        added = [*hub["properties"], {"name": "city"}]
        _change_type(client, graph, owner, "Hubs", hub["key"], {"properties": added})
        untouched = client.get(f"{graph}/models/Hubs/draft/check", headers=owner).json()

        kept = [p for p in added if p["name"] != "lat"]
        change = {"geo": None} if dropped == "place" else {"properties": kept}
        _change_type(client, graph, owner, "Hubs", hub["key"], change)
        checked = client.get(f"{graph}/models/Hubs/draft/check", headers=owner).json()

        assert [p for p in untouched["prechecks"] if p["rule"] == "world"] == []
        warned = [p for p in checked["prechecks"] if p["rule"] == "world"]
        assert len(warned) >= 1, checked["prechecks"]
        for warning in warned:
            assert "europe" in warning["message"] and "Hub" in warning["message"], warning
            assert warning["refuses"] is False
        assert {c["code"]: c["outcome"] for c in checked["checks"]}["worlds.reads"] == "warns"
        assert _keys(_read(client, graph, owner, "Hubs.Hub", "europe")) == ["LHR"]  # a draft changes no read


def test_a_world_whose_area_read_a_place_that_was_published_away_answers_nothing_until_it_is_changed(
    client: TestClient, owner: dict[str, str]
) -> None:
    for graph in _stitched(client, owner, "neo4j"):
        europe = {"name": "europe", "models": ["Ports", "Hubs"], "bbox": EUROPE}
        assert client.post(f"{graph}/worlds", json=europe, headers=owner).status_code == 201
        assert _keys(_read(client, graph, owner, "Hubs.Hub", "europe")) == ["LHR"]

        hub = _draft_type(client, graph, owner, "Hubs", "Hub")
        _change_type(client, graph, owner, "Hubs", hub["key"], {"geo": None})
        _publish(client, graph, owner, "Hubs")
        hubs = _read(client, graph, owner, "Hubs.Hub", "europe")
        ports = _read(client, graph, owner, "Ports.Port", "europe")
        planned = client.post(f"{graph}/query", json={"world": "europe", "start": {"type": "Hubs.Hub"}}, headers=owner)

        for refused in (hubs, ports):  # the whole World, not only the type that lost its place
            assert (refused.status_code, refused.json().get("code")) == (422, "world.invalid"), refused.text
            assert "europe" in refused.json()["detail"] and "Hub" in refused.json()["detail"]
        assert (planned.status_code, planned.json().get("code")) == (422, "plan.out_of_world"), planned.text
        assert _keys(_read(client, graph, owner, "Hubs.Hub")) == ["JFK", "LHR"]

        hub = _draft_type(client, graph, owner, "Hubs", "Hub")
        _change_type(client, graph, owner, "Hubs", hub["key"], {"properties": [*hub["properties"], {"name": "city"}]})
        _publish(client, graph, owner, "Hubs")
        still = _read(client, graph, owner, "Hubs.Hub", "europe")
        assert (still.status_code, still.json().get("code")) == (422, "world.invalid"), still.text

        later = {"name": "later", "models": ["Ports", "Hubs"], "bbox": EUROPE}  # made after: it lost nothing
        assert client.post(f"{graph}/worlds", json=later, headers=owner).status_code == 201
        assert _keys(_read(client, graph, owner, "Hubs.Hub", "later")) == ["JFK", "LHR"]

        cleared = client.patch(f"{graph}/worlds/europe", json={"set_bbox": True, "bbox": None}, headers=owner)
        assert cleared.status_code == 200, cleared.text
        assert _keys(_read(client, graph, owner, "Hubs.Hub", "europe")) == ["JFK", "LHR"]


INHERITED = {  # what a World reads of the abstract Place, the property then dropped, and what it keeps until then
    "condition": (
        {"conditions": {"Places.Place": {"property": "zone", "op": "eq", "value": "eu"}}},
        "zone",
        (["LHR"], ["LHR"]),
    ),
    "field": (
        {
            "fields": [{"model": "Places", "type": "Place", "field": "time", "property": "opened"}],
            "window_to": "1947-12-31T23:59:59Z",
        },
        "opened",
        (["LHR"], []),
    ),
    "place": ({"bbox": EUROPE}, "lat", ([], ["LHR"])),
}


@pytest.mark.parametrize("read", list(INHERITED))
def test_a_world_answers_nothing_once_an_abstract_types_property_it_reads_is_published_away(
    client: TestClient, owner: dict[str, str], read: str
) -> None:
    filters, gone, (ports_before, hubs_before) = INHERITED[read]
    _load("neo4j", NEO4J)
    with GraphDatabase.driver(NEO4J["uri"], auth=(NEO4J.get("username") or "neo4j", NEO4J["password"])) as driver:
        driver.execute_query("MATCH (n) SET n.zone = CASE coalesce(n.code, n.iata) WHEN 'LHR' THEN 'eu' ELSE 'us' END")
    graph = _graph(client, owner, "neo4j", NEO4J, name="places-gone")
    draft = f"{graph}/models/Places/draft/node-types"
    client.post(f"{graph}/models", json={"name": "Places"}, headers=owner)
    place = {
        "name": "Place",
        "abstract": True,
        "properties": [
            {"name": "opened", "range": "date"},
            {"name": "lat", "range": "float"},
            {"name": "lon", "range": "float"},
            {"name": "zone"},
        ],
        "geo": {"lat": "lat", "lon": "lon"},
    }
    try:
        assert client.post(draft, json=place, headers=owner).status_code == 201
        for name, key in (("Port", "code"), ("Hub", "iata")):
            typed = {"name": name, "extends": "Place", "properties": [{"name": key, "key": True}]}
            assert client.post(draft, json=typed, headers=owner).status_code == 201
        _publish(client, graph, owner, "Places")
        created = client.post(f"{graph}/worlds", json={"name": "narrow", "models": ["Places"]} | filters, headers=owner)
        assert created.status_code == 201, created.text
        assert _keys(_read(client, graph, owner, "Places.Port", "narrow")) == ports_before
        assert _keys(_read(client, graph, owner, "Places.Hub", "narrow")) == hubs_before

        shape = _draft_type(client, graph, owner, "Places", "Place")
        change = {"properties": [p for p in shape["properties"] if p["name"] != gone]}
        _change_type(client, graph, owner, "Places", shape["key"], change | ({"geo": None} if gone == "lat" else {}))
        warned = client.get(f"{graph}/models/Places/draft/check", headers=owner).json()["prechecks"]
        _publish(client, graph, owner, "Places")

        assert any(p["rule"] == "world" and "narrow" in p["message"] for p in warned), warned
        for type_ in ("Places.Port", "Places.Hub"):
            refused = _read(client, graph, owner, type_, "narrow")
            assert (refused.status_code, refused.json().get("code")) == (422, "world.invalid"), refused.text
            detail = refused.json()["detail"]
            assert "narrow" in detail and ("Places." in detail if gone == "lat" else gone in detail), detail
        assert _keys(_read(client, graph, owner, "Places.Port")) == ["JFK", "LHR"]
    finally:
        _load("neo4j", NEO4J, wipe_only=True)


@pytest.mark.parametrize("kind", list(DATABASES))
def test_a_plan_over_a_parent_reads_its_subtypes_everywhere_and_hiding_the_parent_hides_them(
    client: TestClient, owner: dict[str, str], kind: str
) -> None:
    _load(kind, DATABASES[kind])
    graph = _graph(client, owner, kind, DATABASES[kind], name=f"places-{kind}")
    draft = f"{graph}/models/Places/draft/node-types"
    client.post(f"{graph}/models", json={"name": "Places"}, headers=owner)
    client.post(draft, json={"name": "Place", "abstract": True}, headers=owner)
    for name, key in (("Port", "code"), ("Hub", "iata")):
        typed = {"name": name, "extends": "Place", "properties": [{"name": key, "key": True}]}
        assert client.post(draft, json=typed, headers=owner).status_code == 201
    published = client.post(f"{graph}/models/Places/publish", json={"note": "test"}, headers=owner)
    hidden = {"name": "no-places", "models": ["Places"], "hidden": [{"model": "Places", "type": "Place"}]}
    client.post(f"{graph}/worlds", json=hidden, headers=owner)
    try:
        ran = client.post(f"{graph}/query", json={"start": {"type": "Places.Place"}}, headers=owner)
        port_in_hidden = {"start": {"type": "Places.Port"}, "world": "no-places"}
        refused = client.post(f"{graph}/query", json=port_in_hidden, headers=owner)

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


def _parse(client: TestClient, graph: str, owner: dict[str, str], text: str, world: str | None = None) -> Any:
    parsed = client.post(
        f"{graph}/query/parse", json={"language": "cypher", "text": text, "world": world}, headers=owner
    )
    assert parsed.status_code == 200, parsed.text
    return parsed.json()


def test_typed_cypher_reads_into_the_builders_plan_and_runs_to_its_result(
    client: TestClient, owner: dict[str, str]
) -> None:
    for graph in _stitched(client, owner, "neo4j"):
        parsed = _parse(client, graph, owner, TYPED)
        typed = client.post(f"{graph}/query", json=parsed["plan"], headers=owner)
        built = client.post(f"{graph}/query", json=PLAN, headers=owner)

        assert parsed["issues"] == []
        assert parsed["plan"]["start"] == PLAN["start"]
        assert [(s["via"], s["direction"], s["to"]) for s in parsed["plan"]["steps"]] == [
            ("Ports.ROUTE", "in", "Ports.Port"),
            ("SERVES", "out", "Hubs.Hub"),
            ("anchor", "both", "Ports.Port"),
        ]
        assert _found(typed.json()) == _found(built.json())


def test_typed_text_names_a_hidden_type_and_an_unsupported_clause_on_their_lines_and_writes_nothing(
    client: TestClient, owner: dict[str, str]
) -> None:
    for graph in _stitched(client, owner, "neo4j"):
        client.post(f"{graph}/worlds", json={"name": "ports", "models": ["Ports"]}, headers=owner)
        write = _parse(client, graph, owner, "CREATE (x:Port {code: 'ZZZ'})\nRETURN x")
        text = "MATCH (p:Port)-[:SERVES]->(h:Hub)\nWHERE p.code = 'LHR'\nRETURN p.code ORDER BY p.opened"
        parsed = _parse(client, graph, owner, text, world="ports")
        ports = client.post(f"{graph}/query", json={"start": {"type": "Ports.Port"}}, headers=owner).json()

        assert parsed["plan"] is None
        assert {(i["code"], i["line"]) for i in parsed["issues"]} == {
            ("plan.out_of_world", 1),
            ("plan.unsupported", 3),
        }
        assert write["plan"] is None
        assert (write["issues"][0]["code"], write["issues"][0]["line"]) == ("plan.unsupported", 1)
        assert len(ports["nodes"]) == 2  # no ZZZ


def test_a_bare_name_two_seen_models_hold_is_ambiguous_and_the_backticked_name_reads(
    client: TestClient, owner: dict[str, str]
) -> None:
    for graph in _stitched(client, owner, "neo4j"):
        drafted = client.post(
            f"{graph}/models/draft-from-data", json={"name": "Docks", "labels": ["Port"]}, headers=owner
        )
        assert drafted.status_code == 201, drafted.text
        published = client.post(f"{graph}/models/Docks/publish", json={"note": "test"}, headers=owner)
        assert published.status_code == 200, published.text
        bare = _parse(client, graph, owner, "MATCH (p:Port)\nRETURN p")
        named = _parse(client, graph, owner, "MATCH (p:`Docks.Port`)\nRETURN p")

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
    client: TestClient, owner: dict[str, str]
) -> None:
    for graph in _stitched(client, owner, "neo4j"):
        cypher = _parse(client, graph, owner, TYPED)
        gremlin = client.post(
            f"{graph}/query/parse", json={"language": "gremlin", "text": GREMLIN_TYPED}, headers=owner
        ).json()
        unsure = client.post(
            f"{graph}/query/parse",
            json={"language": "gremlin", "text": "g.V().hasLabel('Hub')\n  .both('SERVES')"},
            headers=owner,
        ).json()

        assert gremlin == cypher and cypher["issues"] == []
        assert unsure["plan"] is None
        assert [(i["code"], i["line"], i["column"]) for i in unsure["issues"]] == [("plan.bad_step", 2, 9)]
        assert "hasLabel" in unsure["issues"][0]["message"]


def _node_id(client: TestClient, graph: str, owner: dict[str, str], type_: str, key: str, value: str) -> str:
    """The database id of the one node of ``type_`` whose ``key`` is ``value``, quoted for a path."""
    plan = {"start": {"type": type_, "where": [{"property": key, "op": "eq", "value": value}]}}
    found = client.post(f"{graph}/query", json=plan, headers=owner).json()["nodes"]
    return quote(found[0]["id"], safe="")


@pytest.mark.parametrize("kind", list(DATABASES))
def test_expand_counts_match_the_neighbours_read_along_each_row_and_a_node_outside_the_window_is_not_counted(
    client: TestClient, owner: dict[str, str], kind: str
) -> None:
    for graph in _stitched(client, owner, kind):
        node = f"{graph}/nodes/{_node_id(client, graph, owner, 'Ports.Port', 'code', 'LHR')}"
        rows = client.get(f"{node}/expand", headers=owner).json()
        along = [
            client.get(
                f"{node}/neighbours", params={"via": r["via"], "direction": r["direction"]}, headers=owner
            ).json()
            for r in rows
        ]
        first = client.get(f"{node}/neighbours", params={"limit": 1}, headers=owner).json()
        second = client.get(f"{node}/neighbours", params={"limit": 1, "after": 1}, headers=owner).json()
        client.post(f"{graph}/worlds", json=EARLY_EUROPE, headers=owner)
        early = client.get(f"{node}/expand", params={"world": "early-europe"}, headers=owner).json()
        unknown = client.get(f"{node}/neighbours", params={"via": "Ports.NOPE"}, headers=owner)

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
    client: TestClient, owner: dict[str, str], add_user: Callable[..., Account], kind: str
) -> None:
    for graph in _stitched(client, owner, kind):
        client.post(f"{graph}/worlds", json=EARLY_EUROPE, headers=owner)
        plan = {
            "world": "early-europe",
            "start": {"type": "Hubs.Hub", "where": [{"property": "lat", "op": "gt", "value": 10}]},
        }
        ran = client.post(f"{graph}/query", json=plan, headers=owner).json()
        explained = client.post(f"{graph}/query/explain", json=plan, headers=owner).json()
        runs = client.get(f"{graph}/query-runs", headers=owner).json()

        compiled = ran["compiled"]
        lines = compiled["text"].split("\n")
        world = [p["name"] for p in compiled["params"] if p["source"] == "world"]
        assert compiled["world_lines"] and world
        assert all(any(f"${name}" in lines[i - 1] for i in compiled["world_lines"]) for name in world)
        assert 10 in [p["value"] for p in compiled["params"] if p["source"] == "filter"]
        assert explained["plan"]["advice"] == [{"model": "Hubs", "type": "Hub", "property": "lat", "index": "range"}]
        assert len(runs["runs"]) == 1


ROUTE_LHR_JFK = {("Ports.ROUTE", "LHR", "JFK")}


def _route(client: TestClient, graph: str, owner: dict[str, str], miles: dict[str, Any]) -> dict[str, Any]:
    """Every port and the port a route from it reaches, the route held to ``miles``."""
    step = {"via": "Ports.ROUTE", "to": "Ports.Port", "edge_where": [miles]}
    return client.post(f"{graph}/query", json={"start": {"type": "Ports.Port"}, "steps": [step]}, headers=owner).json()


def _around(client: TestClient, graph: str, owner: dict[str, str], name: str, code: str) -> dict[str, Any]:
    """World ``name``: the port ``code`` and what its routes out reach in one hop."""
    seed = {"type": "Ports.Port", "where": {"property": "code", "op": "eq", "value": code}}
    neighbourhood = {"seed": seed, "hops": 1, "direction": "out", "via": ["Ports.ROUTE"]}
    body = {"name": name, "models": ["Ports", "Hubs"], "neighbourhood": neighbourhood}
    created = client.post(f"{graph}/worlds", json=body, headers=owner)
    assert created.status_code == 201, created.text
    return created.json()


@pytest.mark.parametrize("kind", ["neo4j", "tinkergraph"])
def test_a_worlds_condition_tree_and_a_steps_edge_where_keep_the_same_paths_on_cypher_and_gremlin(
    client: TestClient, owner: dict[str, str], kind: str
) -> None:
    for graph in _stitched(client, owner, kind):
        lhr_only = {  # LHR, or JFK and not JFK: a group in a group
            "any": [
                {"property": "code", "op": "eq", "value": "LHR"},
                {
                    "all": [
                        {"property": "code", "op": "eq", "value": "JFK"},
                        {"property": "code", "op": "ne", "value": "JFK"},
                    ]
                },
            ]
        }
        created = client.post(
            f"{graph}/worlds",
            json={"name": "lhr-only", "models": ["Ports"], "conditions": {"Ports.Port": lhr_only}},
            headers=owner,
        )
        ports = client.get(f"{graph}/nodes", params={"type": "Ports.Port", "world": "lhr-only"}, headers=owner)

        long_haul = _route(client, graph, owner, {"property": "miles", "op": "gt", "value": 3000})
        short_hop = _route(client, graph, owner, {"property": "miles", "op": "lt", "value": 500})
        typed = _parse(
            client, graph, owner, "MATCH (a:Port)-[r:ROUTE {miles: 3451}]->(b:Port) WHERE r.miles > 3000 RETURN a, b"
        )

        assert created.status_code == 201, created.text
        assert created.json()["conditions"] == {"Ports.Port": lhr_only}
        assert [n["properties"]["code"] for n in ports.json()["nodes"]] == ["LHR"], ports.text
        assert _found(long_haul)[1] == ROUTE_LHR_JFK, long_haul
        assert short_hop["nodes"] == [], short_hop
        assert typed["plan"]["steps"][0]["edge_where"] == [
            {"property": "miles", "op": "eq", "value": 3451},
            {"property": "miles", "op": "gt", "value": 3000},
        ], typed


@pytest.mark.parametrize("kind", list(DATABASES))
def test_a_neighbourhood_world_reads_only_what_its_seed_reaches_along_its_edge_types(
    client: TestClient, owner: dict[str, str], kind: str
) -> None:
    for graph in _stitched(client, owner, kind):
        from_lhr = _around(client, graph, owner, "from-lhr", "LHR")
        _around(client, graph, owner, "from-jfk", "JFK")
        anything = {"start": {"type": "Ports.Port"}, "steps": [{"via": "Ports.ROUTE", "to": "Ports.Port"}]}
        reached = client.post(f"{graph}/query", json=anything | {"world": "from-lhr"}, headers=owner)
        served = client.post(
            f"{graph}/query",
            json={"world": "from-lhr", "start": {"type": "Ports.Port"}, "steps": [{"via": "SERVES", "to": "Hubs.Hub"}]},
            headers=owner,
        )
        alone = client.get(f"{graph}/nodes", params={"type": "Ports.Port", "world": "from-jfk"}, headers=owner)

        assert from_lhr["neighbourhood"]["via"] == ["Ports.ROUTE"]
        assert _found(reached.json()) == ({("Ports.Port", "LHR"), ("Ports.Port", "JFK")}, ROUTE_LHR_JFK), reached.text
        assert served.json()["nodes"] == [], served.text  # the hub is not reached along ROUTE
        assert [n["properties"]["code"] for n in alone.json()["nodes"]] == ["JFK"], alone.text


def test_a_condition_neighbourhood_or_edge_where_that_does_not_fit_is_refused_with_its_reason(
    client: TestClient, owner: dict[str, str]
) -> None:
    for graph in _stitched(client, owner, "neo4j"):
        code = {"property": "code", "op": "eq", "value": "LHR"}
        deep = {"all": [{"any": [{"all": [{"any": [code]}]}]}]}
        seed = {"type": "Ports.Port", "where": code}
        refused = [
            client.post(f"{graph}/worlds", json={"name": f"bad-{i}", "models": ["Ports"]} | body, headers=owner)
            for i, body in enumerate(
                (
                    {"conditions": {"Ports.Port": {"property": "gate", "op": "eq", "value": "A"}}},
                    {"conditions": {"Ports.Port": {"property": "opened", "op": "contains", "value": "19"}}},
                    {"conditions": {"Ports.Port": deep}},
                    {"conditions": {"Ports.Port": {"any": []}}},
                    {"neighbourhood": {"seed": seed, "hops": 3, "direction": "both", "via": ["Ports.ROUTE"]}},
                    {"neighbourhood": {"seed": seed, "via": ["Hubs.SERVES"]}},
                )
            )
        ]
        on_stitch = client.post(
            f"{graph}/query",
            json={
                "start": {"type": "Ports.Port"},
                "steps": [{"via": "SERVES", "to": "Hubs.Hub", "edge_where": [code]}],
            },
            headers=owner,
        )
        unknown = client.post(
            f"{graph}/query",
            json={
                "start": {"type": "Ports.Port"},
                "steps": [
                    {
                        "via": "Ports.ROUTE",
                        "to": "Ports.Port",
                        "edge_where": [{"property": "gate", "op": "eq", "value": 1}],
                    }
                ],
            },
            headers=owner,
        )

        assert [(r.status_code, r.json()["code"]) for r in refused] == [(422, "world.invalid")] * 6
        assert [r.json()["detail"] for r in refused] == [
            "Ports.Port has no property 'gate'.",
            "contains does not fit Ports.Port.opened, a date.",
            "The condition on Ports.Port nests more than 3 levels of groups.",
            "The condition on Ports.Port has an empty group.",
            "A neighbourhood both takes 1 to 2 hops.",
            "The neighbourhood steps along Hubs.SERVES, which this World does not show.",
        ]
        assert (on_stitch.json()["code"], on_stitch.json()["detail"]) == (
            "plan.bad_step",
            "SERVES is a stitch, with no properties to filter on.",
        ), on_stitch.text
        assert (unknown.json()["code"], unknown.json()["detail"]) == (
            "plan.unknown_property",
            "Ports.ROUTE has no property gate.",
        ), unknown.text


@pytest.mark.parametrize("kind", ["neo4j", "tinkergraph"])
def test_a_preview_counts_what_a_drafted_world_would_hold_and_saves_nothing(
    client: TestClient, owner: dict[str, str], kind: str
) -> None:
    for graph in _stitched(client, owner, kind):
        lhr = {"property": "code", "op": "eq", "value": "LHR"}
        from_lhr = {"seed": {"type": "Ports.Port", "where": lhr}, "hops": 1, "direction": "out", "via": ["Ports.ROUTE"]}
        conditioned = client.post(
            f"{graph}/worlds/preview",
            json={"name": "", "models": ["Ports"], "conditions": {"Ports.Port": lhr}},
            headers=owner,
        )
        grown = client.post(
            f"{graph}/worlds/preview", json={"name": "", "models": ["Ports"], "neighbourhood": from_lhr}, headers=owner
        )
        unfit = client.post(
            f"{graph}/worlds/preview",
            json={"name": "", "models": ["Ports"], "conditions": {"Ports.Port": {"any": []}}},
            headers=owner,
        )

        assert conditioned.json() == {
            "types": [{"model": "Ports", "type": "Port", "count": 1}],
            "seeds": None,
            "members": None,
            "too_large": False,
        }, conditioned.text
        assert grown.json() == {
            "types": [{"model": "Ports", "type": "Port", "count": 2}],
            "seeds": 1,
            "members": 2,
            "too_large": False,
        }, grown.text
        assert (unfit.status_code, unfit.json()["code"]) == (422, "world.invalid")
        assert client.get(f"{graph}/worlds", headers=owner).json()["worlds"] == []
