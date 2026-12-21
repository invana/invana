"""Graphs, models, versions, LinkML and publishing, through the API.

Model work runs over a TinkerGraph connection (``tinkergraph``) and the e2e
``neo4j``; publish changes nothing in either database's schema.
"""

import os
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
import yaml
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
    one = client.get(f"{graph}/models/AirRoutes/export?format=linkml&type=airport", headers=owner)
    no_type = client.get(f"{graph}/models/AirRoutes/export?format=linkml&type=nope", headers=owner)
    file = {"format": "linkml", "content": exported.text, "name": "AirRoutesCopy"}
    dry = client.post(f"{graph}/models/import", json=file | {"dry_run": True}, headers=owner)
    imported = client.post(f"{graph}/models/import", json=file, headers=owner)
    original = client.get(f"{graph}/models/AirRoutes", headers=owner).json()

    assert exported.headers["content-type"].startswith("application/yaml")
    assert 'filename="AirRoutes-v1.yaml"' in exported.headers["content-disposition"]
    assert list(yaml.safe_load(one.text)["classes"]) == ["airport"]  # a type's page: its class alone
    assert 'filename="AirRoutes-airport-v1.yaml"' in one.headers["content-disposition"]
    assert no_type.status_code == 404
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
        kept = client.get(f"{graph}/models/Ports/drafted", headers=owner).json()
        client.post(f"{graph}/models/from-starter/airroutes", headers=owner)
        not_drafted = client.get(f"{graph}/models/AirRoutes/drafted", headers=owner)
        dropped = client.post(f"{graph}/models/Ports/drop", json={"name": "any_index"}, headers=owner)
        driver.execute_query("MATCH (p:Port {code: 'DXB'}) SET p.runways = 'two'")
    findings = client.get(f"{graph}/database", headers=owner).json()["findings"]
    checked = client.get(f"{graph}/global-model", headers=owner).json()

    port = next(t for t in drafted["model"]["draft_version"]["node_types"] if t["name"] == "Port")
    ranges = {p["name"]: (p["range"], p["key"]) for p in port["properties"]}
    edges = {(e["name"], e["source"], e["target"]) for e in drafted["model"]["draft_version"]["edge_types"]}
    assert (unknown.status_code, unknown.json()["code"]) == (422, "validation_failed")
    assert ranges == {"code": ("string", True), "lat": ("float", False), "runways": ("int", False)}
    assert edges == {("IN", "Port", "Country"), ("ROUTE", "Port", "Port")}
    record = drafted["drafted"]
    assert {k: record[k] for k in ("labels", "relationship_types", "nodes_read", "choices_count", "look_count")} == {
        "labels": 2,
        "relationship_types": 2,
        "nodes_read": 4,
        "choices_count": 8,
        "look_count": 0,
    }
    assert [(t["name"], t["properties"], t["key"]) for t in record["node_types"]] == [
        ("Port", 3, "code"),
        ("Country", 1, "code"),
    ]
    assert {
        "source": "Port.lat",
        "became": "lat · float",
        "why": "the 2 sampled values are whole and fractional numbers",
        "look": False,
    } in record["choices"]
    assert {
        "source": "Port.code",
        "became": "code · key",
        "why": "distinct in all 2 sampled nodes, never empty",
        "look": False,
    } in record["choices"]
    assert kept == record  # kept on v1 after it is published
    assert not_drafted.status_code == 404
    assert published.status_code == 200
    assert (dropped.status_code, dropped.json()["code"]) == (422, "validation_failed")  # Invana never drops
    assert {(f["kind"], f["where"]) for f in findings if f["kind"] == "range.unfit"} == {
        ("range.unfit", "Port.runways")
    }
    assert not [f for f in findings if "_inv_" in f["where"]]  # provenance is neither drafted nor drift
    assert drafted["model"]["hue"] == 1
    # drift, run by the publish and again here, stores the labels no model declares
    assert checked["undeclared"] == [{"label": "airport", "count": 3}] and checked["undeclared_checked_at"]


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
    hues = {m["name"]: m["hue"] for m in client.get(f"{graph}/models", headers=owner).json()}
    board = client.get(f"{graph}/global-model", headers=owner).json()["stitches"]
    client.post(f"{graph}/models/Hubs/draft", headers=owner)
    counted = client.get(graph, headers=owner).json()
    hubs = client.get(f"{graph}/models/Hubs", headers=owner).json()
    hub_key = hubs["draft_version"]["node_types"][0]["key"]
    client.delete(f"{graph}/models/Hubs/draft/node-types/{hub_key}", headers=owner)
    hubs_check = client.get(f"{graph}/models/Hubs/draft/check", headers=owner).json()
    warned = hubs_check["prechecks"]
    client.post(f"{graph}/models/Hubs/publish", json={"note": "test"}, headers=owner)
    after = client.get(f"{graph}/stitches", headers=owner).json()

    assert check == {"matched": 1, "from_sampled": 2, "to_sampled": 2, "holds": None}
    assert [({s["from_type"], s["to_type"]}, s["matched"]) for s in suggested] == [({"Port", "Hub"}, 1)]
    assert (anchor.status_code, serves.status_code) == (201, 201)
    assert hues == {"Ports": 1, "Hubs": 2}  # a model a hue of its own, in the order they were made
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
    stitch_check = next(c for c in hubs_check["checks"] if c["code"] == "stitches.ends")
    assert (stitch_check["outcome"], stitch_check["detail"]) == ("warns", "0 of 2")
    assert hubs_check["breaking"] == {"breaking": True, "why": "Breaking: it removes Hub."}
    assert [s["state"] for s in after] == ["removed", "removed"]


def test_a_stitch_is_counted_when_declared_and_the_global_model_lists_a_removed_one_with_its_gone_end(
    client: TestClient, owner: dict[str, str], neo4j_airports: None
) -> None:
    graph = _ports_and_hubs(client, owner)
    anchor = client.post(f"{graph}/stitches", json=ANCHOR, headers=owner).json()
    serves = client.post(f"{graph}/stitches", json={**SERVES, "type": "SERVES"}, headers=owner).json()
    active = client.get(f"{graph}/global-model", headers=owner).json()["stitches"]
    client.post(f"{graph}/models/Hubs/draft", headers=owner)
    hub_key = client.get(f"{graph}/models/Hubs", headers=owner).json()["draft_version"]["node_types"][0]["key"]
    client.delete(f"{graph}/models/Hubs/draft/node-types/{hub_key}", headers=owner)
    client.post(f"{graph}/models/Hubs/publish", json={"note": "test"}, headers=owner)
    removed = client.get(f"{graph}/global-model", headers=owner).json()["stitches"]

    assert (serves["crossings"], bool(serves["counted_at"])) == (1, True)
    assert (anchor["crossings"], bool(anchor["counted_at"])) == (1, True)  # LHR is a Port and a Hub; DXB is not
    assert [(s["state"], s["gone"]) for s in active] == [("active", None)] * 2
    assert [(s["state"], s["gone"]) for s in removed] == [("removed", "to")] * 2


def test_a_draft_check_lists_every_check_and_a_range_the_data_does_not_fit_is_breaking(
    client: TestClient, owner: dict[str, str], neo4j_airports: None
) -> None:
    graph = _ports_and_hubs(client, owner)
    client.post(f"{graph}/models/Ports/draft", headers=owner)
    port = client.get(f"{graph}/models/Ports", headers=owner).json()["draft_version"]["node_types"][0]
    unchanged = client.get(f"{graph}/models/Ports/draft/check", headers=owner).json()
    properties = [p | {"range": "int"} if p["name"] == "code" else p for p in port["properties"]]
    client.patch(f"{graph}/models/Ports/draft/node-types/{port['key']}", json={"properties": properties}, headers=owner)
    changed = client.get(f"{graph}/models/Ports/draft/check", headers=owner).json()

    assert [(c["code"], c["outcome"], c["detail"]) for c in unchanged["checks"]] == [
        ("names.unique", "passed", None),
        ("edges.ends", "passed", None),
        ("types.key", "passed", None),
        ("types.shape", "passed", None),
        ("stitches.ends", "passed", "none end here"),
        ("worlds.reads", "passed", None),
        ("ranges.fit", "passed", "no range changes"),
        ("rules.hold", "passed", None),
    ]
    assert unchanged["breaking"] == {
        "breaking": False,
        "why": "Not breaking: nothing removed, and no range changes.",
    }
    ranges = next(c for c in changed["checks"] if c["code"] == "ranges.fit")
    assert (ranges["outcome"], ranges["detail"]) == ("warns", "every value read (2)")
    assert [(c["where"], c["check"], c["refuses"]) for c in changed["prechecks"] if c["rule"] == "range"] == [
        ("Port.code", "ranges.fit", False)
    ]
    assert changed["breaking"] == {
        "breaking": True,
        "why": "Breaking: the data does not fit the new range of Port.code.",
    }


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
    default = client.get(f"{graph}/worlds/default", headers=owner).json()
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
    assert [w["name"] for w in listed["worlds"]] == ["ports-only"]  # the default World is not stored
    assert (default["name"], default["id"], default["updated_at"]) == ("default", None, None)
    assert (default["models"], default["hidden"], default["conditions"]) == (["Hubs", "Ports"], [], {})
    assert (default["counts"]["node_types"], default["counts"]["hidden_node_types"]) == (2, 0)  # it sees every type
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
    kept = client.delete(f"{graph}/worlds/default", headers=owner)  # answered, but not stored

    assert [(r.status_code, r.json()["code"]) for r in refused] == [(422, "world.invalid")] * 3
    assert kept.status_code == 404
    assert "does not see Hubs" in refused[0].json()["detail"]
    assert again.status_code == 409


def test_a_draft_started_from_an_older_version_copies_it_and_each_version_names_who_made_and_published_it(
    client: TestClient, owner: dict[str, str]
) -> None:
    graph = _graph(client, owner, "tinkergraph", GREMLIN)
    client.patch("/api/auth/me", json={"display_name": "Grace H."}, headers=owner)
    client.post(f"{graph}/models", json={"name": "Fleet"}, headers=owner)
    client.post(
        f"{graph}/models/Fleet/draft/node-types",
        json={"name": "Aircraft", "properties": [{"name": "tail", "key": True}]},
        headers=owner,
    )
    client.post(f"{graph}/models/Fleet/publish", json={"note": "v1"}, headers=owner)
    client.post(f"{graph}/models/Fleet/draft", headers=owner)
    client.post(
        f"{graph}/models/Fleet/draft/node-types",
        json={"name": "Engine", "properties": [{"name": "serial", "key": True}]},
        headers=owner,
    )
    client.post(f"{graph}/models/Fleet/publish", json={"note": "v2"}, headers=owner)

    restored = client.post(f"{graph}/models/Fleet/draft?from=1", headers=owner)
    versions = client.get(f"{graph}/models/Fleet/versions", headers=owner).json()

    assert restored.status_code == 201, restored.text
    assert [t["name"] for t in restored.json()["draft_version"]["node_types"]] == ["Aircraft"]
    assert restored.json()["staged"] == 1  # against the active v2: Engine removed
    assert [(v["number"], v["created_by_name"], v["published_by_name"]) for v in versions] == [
        (3, "Grace H.", None),
        (2, "Grace H.", "Grace H."),
        (1, "Grace H.", "Grace H."),
    ]


def test_a_draft_from_a_missing_version_or_beside_a_draft_is_refused(client: TestClient, owner: dict[str, str]) -> None:
    graph = _graph(client, owner, "tinkergraph", GREMLIN)
    client.post(f"{graph}/models", json={"name": "Fleet"}, headers=owner)
    client.post(
        f"{graph}/models/Fleet/draft/node-types",
        json={"name": "Aircraft", "properties": [{"name": "tail", "key": True}]},
        headers=owner,
    )
    client.post(f"{graph}/models/Fleet/publish", json={"note": "v1"}, headers=owner)

    missing = client.post(f"{graph}/models/Fleet/draft?from=9", headers=owner)
    client.post(f"{graph}/models/Fleet/draft", headers=owner)
    beside = client.post(f"{graph}/models/Fleet/draft?from=1", headers=owner)

    assert (missing.status_code, missing.json()["code"]) == (404, "not_found")
    assert (beside.status_code, beside.json()["code"]) == (409, "conflict")


def test_suggestions_for_one_model_include_a_model_that_has_only_a_draft(
    client: TestClient, owner: dict[str, str], neo4j_airports: None
) -> None:
    graph = _ports_and_hubs(client, owner)
    with GraphDatabase.driver(NEO4J["uri"], auth=("neo4j", NEO4J["password"])) as driver:
        driver.execute_query("CREATE (:Terminal {code: 'DXB'})")
    client.post(f"{graph}/models/draft-from-data", json={"name": "Terminals", "labels": ["Terminal"]}, headers=owner)

    every = client.get(f"{graph}/stitches/suggestions", headers=owner).json()
    terminals = client.get(f"{graph}/stitches/suggestions?model=Terminals", headers=owner).json()
    unknown = client.get(f"{graph}/stitches/suggestions?model=Nope", headers=owner)

    pairs = [({s["from_model"], s["to_model"]}, s["matched"]) for s in every]
    assert sorted(pairs, key=lambda p: sorted(p[0])) == [({"Hubs", "Ports"}, 1), ({"Ports", "Terminals"}, 1)]
    assert [({s["from_type"], s["to_type"]}, s["matched"]) for s in terminals] == [({"Port", "Terminal"}, 1)]
    assert (unknown.status_code, unknown.json()["code"]) == (404, "not_found")


def test_a_node_types_delete_impact_lists_its_edges_rules_worlds_and_records_and_changes_nothing(
    client: TestClient, owner: dict[str, str], neo4j_airports: None
) -> None:
    graph = _ports_and_hubs(client, owner)
    client.post(
        f"{graph}/worlds",
        json={"name": "no-ports", "models": ["Ports"], "hidden": [{"model": "Ports", "type": "Port"}]},
        headers=owner,
    )
    client.post(f"{graph}/models/Ports/draft", headers=owner)
    port = client.get(f"{graph}/models/Ports", headers=owner).json()["draft_version"]["node_types"][0]
    client.post(
        f"{graph}/models/Ports/draft/edge-types",
        json={"name": "NEXT", "source": "Port", "target": "Port"},
        headers=owner,
    )
    before = client.get(f"{graph}/models/Ports", headers=owner).json()

    impact = client.get(f"{graph}/models/Ports/draft/node-types/{port['key']}/delete-impact", headers=owner)
    unknown = client.get(
        f"{graph}/models/Ports/draft/node-types/00000000-0000-0000-0000-000000000000/delete-impact", headers=owner
    )

    assert impact.status_code == 200, impact.text
    assert impact.json() == {
        "type": "Port",
        "edge_types": [{"name": "NEXT", "source": "Port", "target": "Port"}],
        "constraints": [{"property": "code", "rule": "key"}, {"property": "code", "rule": "required"}],
        "worlds": [{"name": "no-ports", "how": "hides it"}],
        "records": 2,
    }
    assert client.get(f"{graph}/models/Ports", headers=owner).json() == before
    assert (unknown.status_code, unknown.json()["code"]) == (404, "not_found")


def _fleet(client: TestClient, owner: dict[str, str]) -> tuple[str, dict]:
    """A Graph with the model Fleet at v1: Aircraft, and an edge type from it to itself."""
    graph = _graph(client, owner, "tinkergraph", GREMLIN)
    client.post(f"{graph}/models", json={"name": "Fleet"}, headers=owner)
    client.post(
        f"{graph}/models/Fleet/draft/node-types",
        json={"name": "Aircraft", "properties": [{"name": "tail", "key": True}]},
        headers=owner,
    )
    client.post(
        f"{graph}/models/Fleet/draft/edge-types",
        json={"name": "FOLLOWS", "source": "Aircraft", "target": "Aircraft"},
        headers=owner,
    )
    v1 = client.post(f"{graph}/models/Fleet/publish", json={"note": "v1"}, headers=owner).json()
    return graph, v1["active_version"]


def test_a_type_icon_applies_at_once_and_carries_to_the_next_version_and_across_a_rename(
    client: TestClient, owner: dict[str, str]
) -> None:
    graph, v1 = _fleet(client, owner)
    key = v1["node_types"][0]["key"]

    put = client.put(f"{graph}/models/Fleet/types/{key}/icon", json={"icon": "plane"}, headers=owner)
    again = client.put(f"{graph}/models/Fleet/types/{key}/icon", json={"icon": "plane"}, headers=owner)
    model = client.get(f"{graph}/models/Fleet", headers=owner).json()
    lens = client.get(f"{graph}/worlds/default", headers=owner).json()["lens"]["models"][0]["active_version"]
    client.post(f"{graph}/models/Fleet/draft", headers=owner)
    client.patch(f"{graph}/models/Fleet/draft/node-types/{key}", json={"name": "Plane"}, headers=owner)
    v2 = client.post(f"{graph}/models/Fleet/publish", json={"note": "renamed"}, headers=owner).json()
    board = client.get(f"{graph}/global-model", headers=owner).json()["models"][0]["active_version"]
    cleared = client.delete(f"{graph}/models/Fleet/types/{key}/icon", headers=owner)
    after = client.get(f"{graph}/models/Fleet/versions/2", headers=owner).json()
    history = client.get(f"{graph}/history", headers=owner).json()["events"]

    assert put.status_code == 200, put.text
    assert put.json() == {"key": key, "icon": "plane"} and again.status_code == 200
    assert model["staged"] == 0 and model["draft"] is None  # no draft, no version
    assert [t["icon"] for t in model["active_version"]["node_types"]] == ["plane"]
    assert [t["icon"] for t in lens["node_types"]] == ["plane"]
    assert v2["active"] == 2 and [(t["name"], t["icon"]) for t in v2["active_version"]["node_types"]] == [
        ("Plane", "plane")
    ]
    assert [(t["name"], t["icon"]) for t in board["node_types"]] == [("Plane", "plane")]
    assert cleared.status_code == 204
    assert [t["icon"] for t in after["node_types"]] == [None]
    icons = [e["detail"] for e in history if e["action"] == "type_icon_changed"]
    assert [(d["model"], d["type"], d["before"], d["after"]) for d in icons] == [
        ("Fleet", "Plane", "plane", None),
        ("Fleet", "Aircraft", None, "plane"),
    ]  # newest first; setting the same icon again records nothing


def test_a_type_icon_outside_the_set_on_an_edge_type_or_in_another_users_graph_is_refused(
    client: TestClient, owner: dict[str, str], add_user: Callable[..., Account]
) -> None:
    graph, v1 = _fleet(client, owner)
    node, edge = v1["node_types"][0]["key"], v1["edge_types"][0]["key"]
    other = _bearer(client, add_user("ada"))

    unknown = client.put(f"{graph}/models/Fleet/types/{node}/icon", json={"icon": "rocket"}, headers=owner)
    hexagon = client.put(f"{graph}/models/Fleet/types/{node}/icon", json={"icon": "hexagon"}, headers=owner)
    on_edge = client.put(f"{graph}/models/Fleet/types/{edge}/icon", json={"icon": "route"}, headers=owner)
    not_theirs = client.put(f"{graph}/models/Fleet/types/{node}/icon", json={"icon": "plane"}, headers=other)

    assert (unknown.status_code, unknown.json()["code"]) == (422, "type.icon_unknown")
    assert hexagon.json()["code"] == "type.icon_unknown"  # the hexagon is what no icon draws
    assert (on_edge.status_code, on_edge.json()["code"]) == (404, "not_found")
    assert (not_theirs.status_code, not_theirs.json()["code"]) == (404, "not_found")
    assert client.get(f"{graph}/models/Fleet", headers=owner).json()["active_version"]["node_types"][0]["icon"] is None


def test_a_models_colour_is_picked_at_creation_and_changed_at_once_without_a_version(
    client: TestClient, owner: dict[str, str]
) -> None:
    graph, _ = _fleet(client, owner)  # Fleet holds the first free slot, 1
    made = client.post(f"{graph}/models", json={"name": "Crew", "hue": 1}, headers=owner).json()
    free = client.post(f"{graph}/models", json={"name": "Ports"}, headers=owner).json()

    changed = client.patch(f"{graph}/models/Fleet", json={"hue": 5}, headers=owner)
    again = client.patch(f"{graph}/models/Fleet", json={"hue": 5}, headers=owner)
    board = {m["name"]: m["hue"] for m in client.get(f"{graph}/global-model", headers=owner).json()["models"]}
    lens = client.get(f"{graph}/worlds/default", headers=owner).json()["lens"]["models"]
    history = client.get(f"{graph}/history", headers=owner).json()["events"]

    assert (made["hue"], free["hue"]) == (1, 2)  # two models may share a slot; absent, the free one
    assert changed.status_code == 200, changed.text
    assert (changed.json()["hue"], changed.json()["active"], changed.json()["draft"]) == (5, 1, None)
    assert again.status_code == 200 and board == {"Crew": 1, "Fleet": 5, "Ports": 2}
    assert [m["hue"] for m in lens if m["name"] == "Fleet"] == [5]
    assert [e["detail"] for e in history if e["action"] == "model_hue_changed"] == [
        {"graph": "airways", "model": "Fleet", "before": 1, "after": 5}
    ]  # changing it to the slot it holds records nothing


def test_a_models_colour_outside_the_eight_or_in_another_users_graph_is_refused(
    client: TestClient, owner: dict[str, str], add_user: Callable[..., Account]
) -> None:
    graph, _ = _fleet(client, owner)
    other = _bearer(client, add_user("ada"))

    zero = client.patch(f"{graph}/models/Fleet", json={"hue": 0}, headers=owner)
    nine = client.post(f"{graph}/models", json={"name": "Crew", "hue": 9}, headers=owner)
    not_theirs = client.patch(f"{graph}/models/Fleet", json={"hue": 3}, headers=other)

    assert (zero.status_code, nine.status_code) == (422, 422)
    assert (not_theirs.status_code, not_theirs.json()["code"]) == (404, "not_found")
    assert client.get(f"{graph}/models/Fleet", headers=owner).json()["hue"] == 1
