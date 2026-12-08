"""Loads from the assistant: the Model built-in reads a dataset's shape, proposes a load (and a publish before it),
and accepting runs the load as the person.

Runs against ``neo4j`` (the two airports of the assistant tests, in the published model ``Air``) and ``s3`` (a
bucket made for each test, holding the datasets); the LLM is not called: ``propose`` runs as a turn would run it.
"""

import json
import time
from collections.abc import Callable, Iterator
from typing import Any

import boto3
import pytest
from fastapi.testclient import TestClient
from neo4j import GraphDatabase
from sqlalchemy import select

from invana.backend.access.identity.models import Principal, User
from invana.backend.ai.tools.registry import ToolRun, call
from invana.backend.graphs.graphs import Graph
from tests.api.test_assistant import (  # noqa: F401 - airports and loopback are fixtures
    NEO4J,
    _builtin,
    _propose,
    _setup,
    _start,
    airports,
    loopback,
)
from tests.api.test_files import STORE
from tests.conftest import Account

LAKE = STORE | {"bucket": "airport-lake", "prefix": "lake"}
AIRPORTS = [{"code": "DUB", "name": "Dublin"}, {"code": "ORK", "name": "Cork"}]
DATASETS = {"lake/airports.jsonl": AIRPORTS, "lake/countries.jsonl": [{"code": "IE", "name": "Ireland"}]}


def _s3() -> Any:
    return boto3.client(
        "s3",
        endpoint_url=LAKE["endpoint_url"],
        aws_access_key_id=LAKE["access_key_id"],
        aws_secret_access_key=LAKE["secret_access_key"],
        region_name="us-east-1",
    )


def _put(key: str, rows: list[dict[str, Any]]) -> None:
    _s3().put_object(Bucket=LAKE["bucket"], Key=key, Body="".join(json.dumps(r) + "\n" for r in rows).encode())


@pytest.fixture
def lake() -> Iterator[None]:
    """A bucket holding the datasets; emptied and deleted afterwards."""
    s3 = _s3()
    s3.create_bucket(Bucket=LAKE["bucket"])
    for key, rows in DATASETS.items():
        _put(key, rows)
    yield
    for item in s3.list_objects_v2(Bucket=LAKE["bucket"]).get("Contents", []):
        s3.delete_object(Bucket=LAKE["bucket"], Key=item["Key"])
    s3.delete_bucket(Bucket=LAKE["bucket"])


def _model_session(client: TestClient, add_user: Callable[..., Account]) -> tuple[str, dict, str]:
    """The Graph, grace's headers, and a session of her Model built-in, with the ``lake`` connection made."""
    graph, admin, _ = _setup(client, add_user)
    made = client.post("/api/connections", json={"name": "lake", "kind": "s3", "config": LAKE}, headers=admin)
    assert made.status_code == 201, made.text
    return graph, admin, _start(client, admin, _builtin(client, admin, "model")).json()["id"]


def _load(dataset: str, type_name: str = "airport") -> dict[str, Any]:
    return {"kind": "load.run", "model": "Air", "type": type_name, "args": {"connection": "lake", "dataset": dataset}}


def _steps(client: TestClient, proposal: str, headers: dict) -> list[dict[str, Any]]:
    return client.get(f"/api/assistant/proposals/{proposal}", headers=headers).json()["steps"]


def _settled(client: TestClient, graph: str, load_id: str, headers: dict) -> dict[str, Any]:
    for _ in range(200):
        load = client.get(f"{graph}/loads/{load_id}", headers=headers).json()
        if load["state"] != "running":
            return load
        time.sleep(0.05)
    raise AssertionError(f"load {load_id} still running")


def _count(label: str) -> int:
    with GraphDatabase.driver(NEO4J["uri"], auth=("neo4j", NEO4J["password"])) as driver:
        return driver.execute_query(f"MATCH (n:{label}) RETURN count(n) AS n").records[0]["n"]


@pytest.mark.usefixtures("airports", "lake")
def test_a_load_step_is_previewed_when_proposed_and_accepting_runs_it_as_the_person(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    graph, admin, session = _model_session(client, add_user)

    told, _ = client.portal.call(_propose, client, "grace", session, [_load("airports.jsonl")])
    proposed = _steps(client, told["proposal"], admin)
    accepted = client.post(f"/api/assistant/proposals/{told['proposal']}/steps/1/accept", headers=admin)
    load = _settled(client, graph, accepted.json()["steps"][0]["result"]["load"], admin)

    assert [(s["kind"], s["issues"]) for s in proposed] == [("load.run", [])]
    assert proposed[0]["args"]["mapping"]["columns"] == {"code": "code", "name": "name"}
    assert {k: proposed[0]["preview"][k] for k in ("rows", "created", "unchanged", "refused")} == {
        "rows": 2,
        "created": 1,
        "unchanged": 1,
        "refused": 0,
    }
    assert accepted.status_code == 200, accepted.text
    assert load["state"] == "written"
    assert _count("airport") == 3


@pytest.mark.usefixtures("airports", "lake")
def test_a_new_type_is_added_published_and_loaded_in_one_proposal(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    graph, admin, session = _model_session(client, add_user)
    country = {
        "kind": "node_type.add",
        "model": "Air",
        "args": {"name": "country", "properties": [{"name": "code", "key": True}, {"name": "name"}]},
    }
    steps = [_load("countries.jsonl", "country"), {"kind": "model.publish", "model": "Air"}, country]
    at = "/api/assistant/proposals/{}/steps/{}/accept"

    told, _ = client.portal.call(_propose, client, "grace", session, steps)
    proposed = _steps(client, told["proposal"], admin)
    too_soon = client.post(at.format(told["proposal"], 3), headers=admin)
    for n in (1, 2):
        assert client.post(at.format(told["proposal"], n), headers=admin).status_code == 200
    published = _steps(client, told["proposal"], admin)
    recounted = client.get(f"{graph}/conformance", headers=admin).json()
    accepted = client.post(at.format(told["proposal"], 3), headers=admin)
    load = _settled(client, graph, accepted.json()["steps"][2]["result"]["load"], admin)

    assert [(s["kind"], s["after"], s["preview"]) for s in proposed] == [
        ("node_type.add", [], None),
        ("model.publish", [1], None),
        ("load.run", [2], None),
    ]
    assert proposed[2]["issues"] == ["Previewed after Air is published."]
    assert too_soon.status_code == 422
    assert published[2]["issues"] == [] and published[2]["preview"]["created"] == 1
    assert "country" in {t["type"] for t in recounted["by_type"]}  # the publish recounted, as one by hand does
    assert accepted.status_code == 200, accepted.text
    assert load["state"] == "written"
    assert _count("country") == 1


@pytest.mark.usefixtures("airports", "lake")
def test_a_publish_refused_for_its_draft_stays_open_to_accept_once_fixed(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    graph, admin, session = _model_session(client, add_user)
    keyless = {"kind": "node_type.add", "model": "Air", "args": {"name": "region", "properties": [{"name": "name"}]}}
    at = "/api/assistant/proposals/{}/steps/{}/accept"

    publish = {"kind": "model.publish", "model": "Air"}
    told, _ = client.portal.call(_propose, client, "grace", session, [keyless, publish])
    assert client.post(at.format(told["proposal"], 1), headers=admin).status_code == 200
    refused = client.post(at.format(told["proposal"], 2), headers=admin)
    after = _steps(client, told["proposal"], admin)
    draft = client.get(f"{graph}/models/Air", headers=admin).json()["draft_version"]
    region = next(t for t in draft["node_types"] if t["name"] == "region")
    keyed = {"properties": [{"name": "name", "key": True}]}
    client.patch(f"{graph}/models/Air/draft/node-types/{region['key']}", json=keyed, headers=admin)
    again = client.post(at.format(told["proposal"], 2), headers=admin)

    assert (refused.status_code, refused.json()["code"]) == (422, "version.invalid")
    assert after[1]["state"] == "open"  # refused as by hand, not stale: fix the draft and accept again
    assert again.status_code == 200, again.text
    assert again.json()["steps"][1]["state"] == "accepted"


@pytest.mark.usefixtures("airports", "lake")
def test_a_load_into_an_edge_type_the_proposal_adds_waits_for_its_ends_loads(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    _, admin, session = _model_session(client, add_user)
    country = {
        "kind": "node_type.add",
        "model": "Air",
        "args": {"name": "country", "properties": [{"name": "code", "key": True}]},
    }
    ends = {"name": "in", "source": "airport", "target": "country"}
    in_country = {"kind": "edge_type.add", "model": "Air", "args": ends}
    steps = [
        country,
        in_country,
        {"kind": "model.publish", "model": "Air"},
        _load("countries.jsonl", "country"),
        _load("airports.jsonl", "in"),
    ]

    told, _ = client.portal.call(_propose, client, "grace", session, steps)
    proposed = {(s["kind"], s["target"].get("type")): s for s in _steps(client, told["proposal"], admin)}

    edge, node = proposed[("load.run", "in")], proposed[("load.run", "country")]
    assert node["n"] in edge["after"]  # a new edge type's load comes after its ends' loads
    assert edge["n"] > node["n"]


@pytest.mark.usefixtures("airports", "lake")
def test_the_assistant_reads_a_datasets_shape_and_never_a_value(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    _model_session(client, add_user)
    state = client.app.state  # type: ignore[attr-defined]

    async def read(tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
        async with state.database.session() as session:
            user = await session.scalar(select(User).where(User.username == "grace"))
            graph = await session.scalar(select(Graph).where(Graph.name == "airways"))
        principal = Principal(user.id, user.username, "access_token")
        run = ToolRun(state.database, state.connector_pool, principal, state.settings, None, graph.id)
        run.skills = frozenset({"datasets.read"})
        return json.loads((await call(run, tool, arguments)).text)

    found = client.portal.call(read, "find_datasets", {"connection": "lake"})
    shape = client.portal.call(read, "read_dataset", {"connection": "lake", "dataset": "airports.jsonl"})

    assert [d["name"] for d in found["connections"][0]["datasets"]] == ["airports.jsonl", "countries.jsonl"]
    assert shape["fields"] == [
        {"name": "code", "type": "string", "empty": 0, "distinct": 2},
        {"name": "name", "type": "string", "empty": 0, "distinct": 2},
    ]
    assert not {"DUB", "ORK", "Dublin", "Cork"} & set(json.dumps(shape).replace('"', " ").split())


@pytest.mark.usefixtures("airports", "lake")
def test_a_load_step_is_stale_once_its_dataset_changed_and_loads_nothing(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    _, admin, session = _model_session(client, add_user)

    told, _ = client.portal.call(_propose, client, "grace", session, [_load("airports.jsonl")])
    _put("lake/airports.jsonl", [*AIRPORTS, {"code": "SXF", "name": "Schönefeld"}])
    accepted = client.post(f"/api/assistant/proposals/{told['proposal']}/steps/1/accept", headers=admin)
    step = _steps(client, told["proposal"], admin)[0]

    assert (accepted.status_code, accepted.json()["code"]) == (409, "proposal.stale")
    assert (step["state"], step["reason"]) == ("stale", "The dataset changed since this was proposed.")
    assert _count("airport") == 2


@pytest.mark.usefixtures("airports", "lake")
def test_a_publish_accepted_from_the_assistant_records_the_stitches_it_removes_as_one_by_hand_does(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    graph, admin, session = _model_session(client, add_user)
    client.post(f"{graph}/models", json={"name": "Hubs"}, headers=admin)
    hub = {"name": "Hub", "properties": [{"name": "code", "key": True}]}
    client.post(f"{graph}/models/Hubs/draft/node-types", json=hub, headers=admin)
    assert client.post(f"{graph}/models/Hubs/publish", json={"note": "t"}, headers=admin).status_code == 200
    stitch = {"kind": "anchor", "from_model": "Air", "from_type": "airport", "from_property": "code"}
    stitch |= {"to_model": "Hubs", "to_type": "Hub", "to_property": "code"}
    assert client.post(f"{graph}/stitches", json=stitch, headers=admin).status_code == 201
    steps = [{"kind": "node_type.remove", "model": "Hubs", "type": "Hub"}, {"kind": "model.publish", "model": "Hubs"}]

    told, _ = client.portal.call(_propose, client, "grace", session, steps)
    for n in (1, 2):
        accepted = client.post(f"/api/assistant/proposals/{told['proposal']}/steps/{n}/accept", headers=admin)
        assert accepted.status_code == 200, accepted.text
    events = client.get("/api/access/audit", params={"limit": 200}, headers=admin).json()["events"]
    removed = [e["detail"] for e in events if e["action"] == "stitch_removed"]

    assert [(d["by_publish"], d["before"]["kind"], d["after"]) for d in removed] == [("Hubs", "anchor", None)]
