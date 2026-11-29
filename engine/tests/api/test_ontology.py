"""Graphs, models, versions, LinkML and publishing, through the API.

Model work runs over a TinkerGraph connection (``gremlin-test``), which manages
no indexes, so publish changes nothing in the database there. Index creation
runs over ``neo4j-test``; both come from ``docker compose --profile test up -d``.
"""

import os
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from neo4j import GraphDatabase

from tests.conftest import Account

NEO4J = {"uri": os.environ.get("INVANA_TEST_NEO4J_URI", "bolt://localhost:7688"), "password": "testpassword"}
GREMLIN = {"url": os.environ.get("INVANA_TEST_GREMLIN_URL", "ws://localhost:8183/gremlin")}


def _bearer(client: TestClient, account: Account) -> dict[str, str]:
    response = client.post("/api/auth/login", json={"username": account.username, "password": account.password})
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _graph(client: TestClient, owner: dict[str, str], kind: str, config: dict, name: str = "airways") -> str:
    connection = client.post(
        "/api/connections", json={"name": f"{name}-db", "kind": kind, "config": config}, headers=owner
    ).json()
    response = client.post("/api/graphs", json={"name": name, "connection_id": connection["id"]}, headers=owner)
    assert response.status_code == 201, response.text
    return f"/api/graphs/{name}"


def _types(version: dict) -> dict:
    """A version's types by name, without lineage keys, for comparing two models."""
    return {
        "nodes": {t["name"]: (t["label"], t["iri"], t["properties"]) for t in version["node_types"]},
        "edges": {e["name"]: (e["type"], e["source"], e["target"], e["properties"]) for e in version["edge_types"]},
    }


@pytest.fixture
def owner(client: TestClient, add_user: Callable[..., Account]) -> dict[str, str]:
    return _bearer(client, add_user("grace"))


def test_a_draft_is_published_then_changed_into_v2_and_v1_retires(client: TestClient, owner: dict[str, str]) -> None:
    graph = _graph(client, owner, "tinkergraph", GREMLIN)

    created = client.post(f"{graph}/models/from-starter/airroutes", headers=owner).json()
    check = client.get(f"{graph}/models/AirRoutes/draft/check", headers=owner).json()
    v1 = client.post(f"{graph}/models/AirRoutes/publish", json={"note": "first"}, headers=owner).json()
    client.post(f"{graph}/models/AirRoutes/draft", headers=owner)
    airport = next(t for t in v1["active_version"]["node_types"] if t["name"] == "airport")
    properties = [*airport["properties"], {"name": "opened", "range": "date"}]
    client.patch(
        f"{graph}/models/AirRoutes/draft/node-types/{airport['key']}", json={"properties": properties}, headers=owner
    )
    v2 = client.post(f"{graph}/models/AirRoutes/publish", json={"note": "opened"}, headers=owner).json()
    versions = client.get(f"{graph}/models/AirRoutes/versions", headers=owner).json()
    changes = client.get(f"{graph}/models/AirRoutes/versions/2/diff", headers=owner).json()
    board = client.get(f"{graph}/global-model", headers=owner).json()

    assert (created["draft"], created["active"], created["node_types"]) == (1, None, 3)
    assert check["issues"] == [] and check["indexes"]["supported"] is False and len(check["staged"]) > 0
    assert (v1["active"], v1["draft"]) == (1, None)
    assert (v2["active"], v2["draft"], v2["staged"]) == (2, None, 0)
    assert [(v["number"], v["state"], v["published_by"]) for v in versions] == [
        (2, "active", "grace"),
        (1, "retired", "grace"),
    ]
    assert [{k: v for k, v in c.items() if k != "key"} for c in changes] == [
        {"kind": "added", "target": "property", "where": "airport.opened", "before": None, "after": "date"}
    ]
    assert [m["name"] for m in board["models"]] == ["AirRoutes"]


def test_a_linkml_export_imports_back_to_the_same_types(client: TestClient, owner: dict[str, str]) -> None:
    graph = _graph(client, owner, "tinkergraph", GREMLIN)
    client.post(f"{graph}/models/from-starter/airroutes", headers=owner)
    airport = client.get(f"{graph}/models/AirRoutes", headers=owner).json()["draft_version"]["node_types"][0]
    client.patch(
        f"{graph}/models/AirRoutes/draft/node-types/{airport['key']}",
        json={"iri": "https://schema.org/Airport"},
        headers=owner,
    )

    exported = client.get(f"{graph}/models/AirRoutes/export?format=linkml", headers=owner)
    file = {"format": "linkml", "content": exported.text, "name": "AirRoutesCopy"}
    dry = client.post(f"{graph}/models/import", json=file | {"dry_run": True}, headers=owner)
    imported = client.post(f"{graph}/models/import", json=file, headers=owner)
    original = client.get(f"{graph}/models/AirRoutes", headers=owner).json()

    assert exported.headers["content-type"].startswith("application/yaml")
    assert 'filename="AirRoutes-v1.yaml"' in exported.headers["content-disposition"]
    assert (dry.status_code, dry.json()["model"], dry.json()["draft"]["name"]) == (200, None, "AirRoutesCopy")
    assert imported.status_code == 201
    assert _types(imported.json()["model"]["draft_version"]) == _types(original["draft_version"])
    assert "https://schema.org/Airport" in {t["iri"] for t in original["draft_version"]["node_types"]}


def test_a_subtype_answers_what_it_inherits_and_keeps_its_parent_through_linkml(
    client: TestClient, owner: dict[str, str]
) -> None:
    graph = _graph(client, owner, "tinkergraph", GREMLIN)
    draft = f"{graph}/models/Carriers/draft/node-types"
    client.post(f"{graph}/models", json={"name": "Carriers"}, headers=owner)
    client.post(draft, json={"name": "Organization", "abstract": True, "properties": [{"name": "name"}]}, headers=owner)
    airline = {"name": "Airline", "extends": "Organization", "properties": [{"name": "iata", "key": True}]}
    client.post(draft, json=airline, headers=owner)
    types = {
        t["name"]: t
        for t in client.get(f"{graph}/models/Carriers", headers=owner).json()["draft_version"]["node_types"]
    }

    orphan = client.post(draft, json={"name": "Orphan", "extends": "Missing"}, headers=owner)
    remove_parent = client.delete(f"{draft}/{types['Organization']['key']}", headers=owner)
    exported = client.get(f"{graph}/models/Carriers/export?format=linkml", headers=owner)
    file = {"format": "linkml", "content": exported.text, "name": "CarriersCopy"}
    copied = client.post(f"{graph}/models/import", json=file, headers=owner).json()["model"]["draft_version"]
    copy = {t["name"]: (t["extends"], t["abstract"]) for t in copied["node_types"]}

    assert types["Airline"]["extends"] == "Organization"
    assert [(i["source"], i["property"]["name"]) for i in types["Airline"]["inherited"]] == [("Organization", "name")]
    assert (orphan.status_code, remove_parent.status_code) == (422, 422)
    assert "Airline extend Organization" in remove_parent.json()["detail"]
    assert copy == {"Organization": (None, True), "Airline": ("Organization", False)}


def test_an_owl_file_imports_the_picked_types_and_a_model_exports_as_owl_and_shacl(
    client: TestClient, owner: dict[str, str]
) -> None:
    graph = _graph(client, owner, "tinkergraph", GREMLIN)
    owl = (Path(__file__).parents[1] / "backend" / "ontology" / "fixtures" / "aviation.ttl").read_text()
    file = {"format": "owl", "content": owl, "types": ["Airline"]}

    dry = client.post(f"{graph}/models/import", json=file | {"dry_run": True}, headers=owner).json()
    imported = client.post(f"{graph}/models/import", json=file, headers=owner)
    shacl = client.get(f"{graph}/models/Aviation/export?format=shacl", headers=owner)
    json_ld = client.get(f"{graph}/models/Aviation/export?format=owl&syntax=json-ld", headers=owner)
    airline = next(t for t in imported.json()["model"]["draft_version"]["node_types"] if t["name"] == "Airline")

    assert dry["model"] is None
    assert {t["subject"]: t["kind"] for t in dry["report"]["types"]["items"]}["Organization"] == "pulled_in"
    assert (imported.status_code, airline["extends"], airline["iri"]) == (
        201, "Organization", "https://example.org/aviation#Airline"
    )  # fmt: skip
    assert shacl.headers["content-type"].startswith("text/turtle")
    assert 'filename="Aviation-v1.shacl.ttl"' in shacl.headers["content-disposition"]
    assert json_ld.headers["content-type"].startswith("application/ld+json")


def test_an_invalid_draft_and_a_missing_draft_are_refused(
    client: TestClient, owner: dict[str, str], add_user: Callable[..., Account]
) -> None:
    graph = _graph(client, owner, "tinkergraph", GREMLIN)
    client.post(f"{graph}/models", json={"name": "Fleet"}, headers=owner)
    client.post(f"{graph}/models/Fleet/draft/node-types", json={"name": "Aircraft"}, headers=owner)

    no_key = client.post(f"{graph}/models/Fleet/publish", json={"note": "test"}, headers=owner)
    client.patch(
        f"{graph}/models/Fleet/draft/node-types/"
        + client.get(f"{graph}/models/Fleet", headers=owner).json()["draft_version"]["node_types"][0]["key"],
        json={"properties": [{"name": "tail", "key": True, "required": True}]},
        headers=owner,
    )
    client.post(f"{graph}/models/Fleet/publish", json={"note": "test"}, headers=owner)
    no_draft = client.post(f"{graph}/models/Fleet/draft/node-types", json={"name": "Engine"}, headers=owner)
    bad_name = client.post(f"{graph}/models", json={"name": "my own model"}, headers=owner)
    bad_schema = client.post(
        f"{graph}/models/import", json={"format": "linkml", "content": "name: air-routes\n"}, headers=owner
    )
    bad_format = client.post(f"{graph}/models/import", json={"format": "owl2", "content": ""}, headers=owner)
    connection_id = client.get(graph, headers=owner).json()["connection_id"]
    second_graph = client.post("/api/graphs", json={"name": "again", "connection_id": connection_id}, headers=owner)

    assert (no_key.status_code, no_key.json()["code"]) == (422, "version.invalid")
    assert "Aircraft has no key property" in no_key.json()["detail"]
    assert (no_draft.status_code, no_draft.json()["code"]) == (409, "version.not_draft")
    assert (bad_name.status_code, bad_name.json()["code"]) == (422, "validation_failed")
    assert "'my own model' is not a model name" in bad_name.json()["detail"]
    assert (bad_schema.status_code, bad_schema.json()["code"]) == (422, "validation_failed")
    assert bad_format.status_code == 422
    assert second_graph.status_code == 409


@pytest.fixture
def neo4j_airports() -> Iterator[None]:
    """Two airports sharing an ICAO code and one with no code in the test Neo4j, and no indexes but the defaults."""
    with GraphDatabase.driver(NEO4J["uri"], auth=("neo4j", NEO4J["password"])) as driver:

        def wipe() -> None:
            driver.execute_query("MATCH (n) DETACH DELETE n")
            for record in driver.execute_query("SHOW CONSTRAINTS YIELD name").records:
                driver.execute_query(f"DROP CONSTRAINT `{record['name']}` IF EXISTS")
            for record in driver.execute_query("SHOW INDEXES YIELD name, type WHERE type <> 'LOOKUP'").records:
                driver.execute_query(f"DROP INDEX `{record['name']}` IF EXISTS")

        wipe()
        driver.execute_query(
            "CREATE (:airport {code: 'LHR', icao: 'EGLL'}), (:airport {code: 'LGW', icao: 'EGLL'}),"
            " (:airport {icao: 'OMDB'})"
        )
        yield
        wipe()


def test_a_repeat_refuses_publish_before_any_change_and_a_missing_value_only_warns(
    client: TestClient, owner: dict[str, str], neo4j_airports: None
) -> None:
    graph = _graph(client, owner, "neo4j", NEO4J)
    client.post(f"{graph}/models/from-starter/airroutes", headers=owner)

    check = client.get(f"{graph}/models/AirRoutes/draft/check", headers=owner).json()
    refused = client.post(f"{graph}/models/AirRoutes/publish", json={"note": "test"}, headers=owner)
    still = client.get(f"{graph}/models/AirRoutes", headers=owner).json()

    planned = {(i["label"], tuple(i["keys"]), i["kind"]) for i in check["indexes"]["create"]}
    assert check["indexes"]["supported"] is True
    assert {
        ("airport", ("code",), "unique"),
        ("airport", ("icao",), "unique"),
        ("airport", ("desc",), "text"),
    } <= planned
    prechecks = {(c["where"], c["rule"]): (c["count"], c["refuses"]) for c in check["prechecks"]}
    assert prechecks[("airport.icao", "unique")] == (1, True)
    assert prechecks[("airport.code", "required")] == (1, False)
    assert (refused.status_code, refused.json()["code"]) == (422, "publish.precheck_failed")
    assert "airport.icao: 1 value is held by more than one node (2 nodes in all)" in refused.json()["detail"]
    assert (still["active"], still["draft"]) == (None, 1)
    with GraphDatabase.driver(NEO4J["uri"], auth=("neo4j", NEO4J["password"])) as driver:
        assert driver.execute_query("SHOW CONSTRAINTS YIELD name").records == []  # nothing was created

    with GraphDatabase.driver(NEO4J["uri"], auth=("neo4j", NEO4J["password"])) as driver:
        driver.execute_query("MATCH (a:airport {code: 'LGW'}) DELETE a")
    published = client.post(f"{graph}/models/AirRoutes/publish", json={"note": "test"}, headers=owner)
    client.post(f"{graph}/models/AirRoutes/draft", headers=owner)
    after = client.get(f"{graph}/models/AirRoutes/draft/check", headers=owner).json()

    assert (published.status_code, published.json()["active"]) == (200, 1)
    assert after["indexes"]["create"] == []


def test_drift_finds_what_was_changed_by_hand_and_repair_and_adopt_bring_it_back(
    client: TestClient, owner: dict[str, str], add_user: Callable[..., Account], neo4j_airports: None
) -> None:
    graph = _graph(client, owner, "neo4j", NEO4J)
    model = f"{graph}/models/AirRoutes"
    client.post(f"{graph}/models/from-starter/airroutes", headers=owner)
    with GraphDatabase.driver(NEO4J["uri"], auth=("neo4j", NEO4J["password"])) as driver:
        driver.execute_query("MATCH (a:airport {code: 'LGW'}) DELETE a")
        assert client.post(f"{model}/publish", json={"note": "test"}, headers=owner).status_code == 200
        code = driver.execute_query(
            "SHOW CONSTRAINTS YIELD name, labelsOrTypes, properties "
            "WHERE labelsOrTypes = ['airport'] AND properties = ['code'] RETURN name"
        ).records[0]["name"]
        driver.execute_query(f"DROP CONSTRAINT `{code}`")
        driver.execute_query("CREATE INDEX by_hand FOR (n:airport) ON (n.city)")

    before = client.get(f"{graph}/database", headers=owner).json()["findings"]
    repaired = client.post(f"{model}/repair", headers=owner)
    after = client.get(f"{graph}/database", headers=owner).json()["findings"]
    adopted = client.post(
        f"{model}/draft/adopt", json={"label": "airport", "keys": ["city"], "kind": "range"}, headers=owner
    )

    def found(findings: list[dict[str, Any]]) -> set[tuple[str, str]]:
        return {(f["kind"], f["where"]) for f in findings if f["kind"].startswith("index.")}

    assert found(before) == {("index.missing", "airport.code"), ("index.undeclared", "airport.city")}
    assert [(i["keys"], i["kind"]) for i in repaired.json()["created"]] == [(["code"], "unique")]
    assert found(after) == {("index.undeclared", "airport.city")}
    city = next(
        p
        for t in adopted.json()["draft_version"]["node_types"]
        if t["name"] == "airport"
        for p in t["properties"]
        if p["name"] == "city"
    )
    assert city["index"] == "range"
    assert client.get(graph, headers=owner).json()["drift"] == len(after)


def test_a_model_drafted_from_the_data_infers_its_types_and_drift_finds_a_value_that_no_longer_fits(
    client: TestClient, owner: dict[str, str], neo4j_airports: None
) -> None:
    graph = _graph(client, owner, "neo4j", NEO4J)
    with GraphDatabase.driver(NEO4J["uri"], auth=("neo4j", NEO4J["password"])) as driver:
        driver.execute_query(
            "CREATE (uk:Country {code: 'UK'}), (ae:Country {code: 'AE'}),"
            " (l:Port {code: 'LHR', lat: 51.47, runways: 2, _inv_load_id: 'a-load'})-[:IN]->(uk),"
            " (d:Port {code: 'DXB', lat: 25, runways: 2})-[:IN]->(ae), (l)-[:ROUTE]->(d)"
        )
        unknown = client.post(
            f"{graph}/models/draft-from-data", json={"name": "Ports", "labels": ["Harbour"]}, headers=owner
        )
        drafted = client.post(
            f"{graph}/models/draft-from-data", json={"name": "Ports", "labels": ["Port", "Country"]}, headers=owner
        ).json()
        published = client.post(f"{graph}/models/Ports/publish", json={"note": "test"}, headers=owner)
        driver.execute_query("MATCH (p:Port {code: 'DXB'}) SET p.runways = 'two'")
    findings = client.get(f"{graph}/database", headers=owner).json()["findings"]

    port = next(t for t in drafted["model"]["draft_version"]["node_types"] if t["name"] == "Port")
    ranges = {p["name"]: (p["range"], p["key"]) for p in port["properties"]}
    edges = {(e["name"], e["source"], e["target"]) for e in drafted["model"]["draft_version"]["edge_types"]}
    assert (unknown.status_code, unknown.json()["code"]) == (422, "validation_failed")
    assert ranges == {"code": ("string", True), "lat": ("float", False), "runways": ("int", False)}
    assert edges == {("IN", "Port", "Country"), ("ROUTE", "Port", "Port")}
    assert {"where": "Port.lat", "reason": "float: the 2 sampled values are whole and fractional numbers."} in drafted[
        "reasons"
    ]
    assert published.status_code == 200
    assert {(f["kind"], f["where"]) for f in findings if f["kind"] == "range.unfit"} == {
        ("range.unfit", "Port.runways")
    }
    assert not [f for f in findings if "_inv_" in f["where"]]  # provenance is neither drafted nor drift


def _ports_and_hubs(client: TestClient, owner: dict[str, str]) -> str:
    """Two published models over the test Neo4j, Ports and Hubs, drafted from the data."""
    graph = _graph(client, owner, "neo4j", NEO4J)
    with GraphDatabase.driver(NEO4J["uri"], auth=("neo4j", NEO4J["password"])) as driver:
        driver.execute_query(
            "CREATE (:Port {code: 'DXB'}), (p:Port {code: 'LHR'})-[:SERVES]->(:Hub {iata: 'LHR'}), (:Hub {iata: 'JFK'})"
        )
    for name, label in (("Ports", "Port"), ("Hubs", "Hub")):
        client.post(f"{graph}/models/draft-from-data", json={"name": name, "labels": [label]}, headers=owner)
        assert client.post(f"{graph}/models/{name}/publish", json={"note": "test"}, headers=owner).status_code == 200
    return graph


ANCHOR = {
    "kind": "anchor",
    "from_model": "Ports",
    "from_type": "Port",
    "from_property": "code",
    "to_model": "Hubs",
    "to_type": "Hub",
    "to_property": "iata",
}
SERVES = {"kind": "relationship", "from_model": "Ports", "from_type": "Port", "to_model": "Hubs", "to_type": "Hub"}


def test_stitches_are_checked_against_the_data_and_a_publish_that_drops_an_end_removes_them(
    client: TestClient, owner: dict[str, str], add_user: Callable[..., Account], neo4j_airports: None
) -> None:
    graph = _ports_and_hubs(client, owner)

    check = client.post(f"{graph}/stitches/check", json=ANCHOR, headers=owner).json()
    suggested = client.get(f"{graph}/stitches/suggestions", headers=owner).json()
    anchor = client.post(f"{graph}/stitches", json=ANCHOR, headers=owner)
    serves = client.post(f"{graph}/stitches", json={**SERVES, "type": "SERVES"}, headers=owner)
    board = client.get(f"{graph}/global-model", headers=owner).json()["stitches"]
    client.post(f"{graph}/models/Hubs/draft", headers=owner)
    counted = client.get(graph, headers=owner).json()
    hubs = client.get(f"{graph}/models/Hubs", headers=owner).json()
    hub_key = hubs["draft_version"]["node_types"][0]["key"]
    client.delete(f"{graph}/models/Hubs/draft/node-types/{hub_key}", headers=owner)
    warned = client.get(f"{graph}/models/Hubs/draft/check", headers=owner).json()["prechecks"]
    client.post(f"{graph}/models/Hubs/publish", json={"note": "test"}, headers=owner)
    after = client.get(f"{graph}/stitches", headers=owner).json()

    assert check == {"matched": 1, "from_sampled": 2, "to_sampled": 2, "holds": None}
    assert [({s["from_type"], s["to_type"]}, s["matched"]) for s in suggested] == [({"Port", "Hub"}, 1)]
    assert (anchor.status_code, serves.status_code) == (201, 201)
    assert serves.json()["name"] == "SERVES"
    assert len(board) == 2
    assert {k: counted[k] for k in ("models", "node_types", "edge_types", "stitches", "drafts")} == {
        "models": 2,
        "node_types": 2,
        "edge_types": 0,
        "stitches": 2,
        "drafts": 1,
    }
    assert [w["rule"] for w in warned if w["rule"] == "stitch"] == ["stitch", "stitch"]
    assert [s["state"] for s in after] == ["removed", "removed"]


def test_a_stitch_inside_one_model_to_a_missing_type_or_not_in_the_data_is_refused(
    client: TestClient, owner: dict[str, str], neo4j_airports: None
) -> None:
    graph = _ports_and_hubs(client, owner)

    refused = [
        client.post(f"{graph}/stitches", json=body, headers=owner)
        for body in (
            {**ANCHOR, "to_model": "Ports", "to_type": "Port", "to_property": "code"},
            {**ANCHOR, "to_type": "Harbour"},
            {**SERVES, "type": "FLIES_TO"},
        )
    ]

    assert [(r.status_code, r.json()["code"]) for r in refused] == [(422, "stitch.invalid")] * 3
    assert "no FLIES_TO relationships" in refused[2].json()["detail"]


def test_an_edge_type_is_checked_against_the_data_before_connect_adds_it(
    client: TestClient, owner: dict[str, str], add_user: Callable[..., Account], neo4j_airports: None
) -> None:
    graph = _graph(client, owner, "neo4j", NEO4J)
    with GraphDatabase.driver(NEO4J["uri"], auth=("neo4j", NEO4J["password"])) as driver:
        driver.execute_query("CREATE (:Port {code: 'LHR'})-[:SERVES]->(:Hub {iata: 'LHR'})")
    client.post(f"{graph}/models/draft-from-data", json={"name": "Air", "labels": ["Port", "Hub"]}, headers=owner)
    check = f"{graph}/models/Air/draft/edge-types/check"

    held = client.post(check, json={"source": "Port", "target": "Hub", "type": "SERVES"}, headers=owner)
    reversed_ = client.post(check, json={"source": "Hub", "target": "Port", "type": "SERVES"}, headers=owner)
    unknown = client.post(check, json={"source": "Port", "target": "Gate", "type": "SERVES"}, headers=owner)

    assert held.json() == {"holds": True, "sampled": 2000}
    assert reversed_.json()["holds"] is False
    assert unknown.status_code == 404
    assert "no node type Gate" in unknown.json()["detail"]


def test_a_world_hides_a_type_of_a_model_drafted_from_the_data_and_its_stitch(
    client: TestClient, owner: dict[str, str], neo4j_airports: None
) -> None:
    graph = _ports_and_hubs(client, owner)
    client.post(f"{graph}/stitches", json=ANCHOR, headers=owner)

    created = client.post(
        f"{graph}/worlds",
        json={"name": "ports-only", "models": ["Ports", "Hubs"], "hidden": [{"model": "Hubs", "type": "Hub"}]},
        headers=owner,
    )
    world = client.get(f"{graph}/worlds/ports-only", headers=owner).json()
    listed = client.get(f"{graph}/worlds", headers=owner).json()
    refused = client.delete(f"{graph}/models/Hubs", headers=owner)  # the World still sees it
    after = client.get(f"{graph}/worlds/ports-only", headers=owner).json()

    assert created.status_code == 201
    assert world["hidden"] == [{"model": "Hubs", "type": "Hub", "kind": "node"}]
    assert {m["name"]: [t["name"] for t in m["active_version"]["node_types"]] for m in world["lens"]["models"]} == {
        "Ports": ["Port"],
        "Hubs": [],
    }
    assert world["lens"]["stitches"] == []
    assert world["counts"] == {
        "models": 2,
        "node_types": 1,
        "edge_types": 0,
        "stitches": 0,
        "hidden_node_types": 1,
        "hidden_edge_types": 0,
        "hidden_stitches": 1,
    }
    assert [w["name"] for w in listed["worlds"]] == ["ports-only"]
    assert (refused.status_code, refused.json()["blocked_by"][0]["name"]) == (409, "ports-only")
    assert (after["models"], after["hidden"]) == (world["models"], world["hidden"])


def test_a_world_that_hides_outside_its_models_or_repeats_a_name_is_refused(
    client: TestClient, owner: dict[str, str], add_user: Callable[..., Account], neo4j_airports: None
) -> None:
    graph = _ports_and_hubs(client, owner)
    client.post(f"{graph}/worlds", json={"name": "ports", "models": ["Ports"]}, headers=owner)

    refused = [
        client.post(f"{graph}/worlds", json=body, headers=owner)
        for body in (
            {"name": "unseen", "models": ["Ports"], "hidden": [{"model": "Hubs", "type": "Hub"}]},
            {"name": "harbour", "models": ["Ports"], "hidden": [{"model": "Ports", "type": "Harbour"}]},
            {"name": "default", "models": ["Ports"]},
        )
    ]
    again = client.post(f"{graph}/worlds", json={"name": "ports"}, headers=owner)

    assert [(r.status_code, r.json()["code"]) for r in refused] == [(422, "world.invalid")] * 3
    assert "does not see Hubs" in refused[0].json()["detail"]
    assert again.status_code == 409
