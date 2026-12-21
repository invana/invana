"""Recent and search: search opens on the caller's recent work, finds by name ignoring case, and is the caller's own.

Runs against ``neo4j`` with the Ports and Hubs graph of ``test_queryplan``.
"""

# ruff: noqa: RUF001, RUF003 — places are joined with ›, as Studio's breadcrumb is

from collections.abc import Callable
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from tests.api.test_boards import SPEC
from tests.api.test_graphdata import AIRPORT, GRAPH
from tests.api.test_ontology import _bearer, _fleet, _graph
from tests.api.test_queryplan import DATABASES, _stitched
from tests.api.test_storage import bucket  # noqa: F401 - the fixture
from tests.backend.graphdata.test_loads import AIRPORTS, _model, air  # noqa: F401 - the fixture
from tests.conftest import Account


@pytest.fixture
def owner(client: TestClient, add_user: Callable[..., Account]) -> dict[str, str]:
    return _bearer(client, add_user("grace"))


def test_search_opens_on_recent_work_and_finds_a_type_ignoring_case(client: TestClient, owner: dict[str, str]) -> None:
    for graph in _stitched(client, owner, "neo4j"):
        name = graph.rsplit("/", 1)[-1]
        board = client.post(f"{graph}/boards", json={"title": "Ports and hubs", "spec": SPEC}, headers=owner).json()
        for place in (
            {"area": "explore", "section": "board", "board": board["id"]},
            {"area": "model", "section": "type", "model": "Ports", "type": "Port"},
            {"area": "model", "section": "performance"},
            {"area": "explore", "section": "board", "board": board["id"]},  # opened again: back on top
        ):
            assert client.put(f"{graph}/place", json=place, headers=owner).status_code == 204
        empty = client.get("/api/me/search", params={"graph": name}, headers=owner).json()
        found = client.get("/api/me/search", params={"q": "PORT", "graph": name}, headers=owner).json()
        boards = client.get("/api/me/search", params={"kind": "board"}, headers=owner).json()

        assert [(i["kind"], i["name"], i["detail"]) for i in empty["recent"]] == [
            ("board", "Ports and hubs", f"{name} › Explore"),
            ("view", "Performance", f"{name} › Model"),
            ("type", "Port", f"{name} › Model › Ports"),
        ]
        assert empty["recent"][0]["place"]["board"] == board["id"]
        assert [(s["kind"], s["title"]) for s in empty["suggested"]] == [
            ("upload_data", "Upload data"),
            ("new_graph", "New Graph"),
        ]
        assert (empty["suggested"][0]["place"]["section"], empty["suggested"][1]["place"]) == ("loads", None)
        assert [(r["kind"], r["name"]) for r in found["results"]] == [
            ("type", "Port"),
            ("board", "Ports and hubs"),
            ("model", "Ports"),
        ]
        assert found["results"][0]["opened_at"] is not None and found["results"][2]["opened_at"] is None
        assert (found["counts"]["type"], found["counts"]["model"], found["counts"]["board"]) == (1, 1, 1)
        assert [r["name"] for r in boards["results"]] == ["Ports and hubs"]


def test_another_persons_work_is_never_found_and_an_eleventh_pin_is_refused(
    client: TestClient, owner: dict[str, str], add_user: Callable[..., Account]
) -> None:
    other = _bearer(client, add_user("ada"))
    for graph in _stitched(client, owner, "neo4j"):
        name = graph.rsplit("/", 1)[-1]
        for n in range(11):
            board = client.post(f"{graph}/boards", json={"title": f"Board {n}", "spec": SPEC}, headers=owner).json()
            place = {"area": "explore", "section": "board", "board": board["id"]}
            client.put(f"{graph}/place", json=place, headers=owner)
        recent = client.get("/api/me/search", headers=owner).json()["recent"]
        pins = [
            client.put("/api/me/recents/pin", json={"graph": name, "item": r["item"], "pinned": True}, headers=owner)
            for r in recent
        ]
        unknown = client.put(
            "/api/me/recents/pin", json={"graph": name, "item": "board:x", "pinned": True}, headers=owner
        )
        mine = client.get("/api/me/search", headers=owner).json()
        theirs = client.get("/api/me/search", params={"q": "board"}, headers=other).json()

        assert [p.status_code for p in pins] == [204] * 10 + [422]
        assert pins[-1].json()["code"] == "recent.pin_limit"
        assert unknown.status_code == 404
        assert (len(mine["pinned"]), len(mine["recent"])) == (10, 1)
        assert (theirs["results"], theirs["counts"]["board"]) == ([], 0)
        assert client.get("/api/me/search", params={"graph": name}, headers=other).status_code == 404


def test_a_preview_reads_a_types_draft_boards_and_views_facts(client: TestClient, owner: dict[str, str]) -> None:
    for graph in _stitched(client, owner, "neo4j"):
        port = client.get(f"{graph}/models/Ports", headers=owner).json()["active_version"]["node_types"][0]
        board = client.post(f"{graph}/boards", json={"title": "Ports and hubs", "spec": SPEC}, headers=owner).json()
        client.post(f"{graph}/models/Ports/draft", headers=owner)
        client.post(f"{graph}/models/Ports/draft/node-types", json={"name": "Dock", "properties": []}, headers=owner)

        def facts(at: str = graph, **params: str) -> dict[str, str | None]:
            out = client.get(f"{at}/preview", params=params, headers=owner)
            assert out.status_code == 200, out.text
            return {f["label"]: f["value"] for f in out.json()["facts"]}

        typed = facts(kind="type", model="Ports", type=port["key"])
        draft = client.get(f"{graph}/preview", params={"kind": "draft", "model": "Ports"}, headers=owner).json()

        assert (typed["Model"], typed["Kind"], typed["Key"]) == ("Ports", "Node type", "code")
        assert typed["Properties"].startswith(f"{len(port['properties'])} · ")
        assert draft["lines"] == ["+ node type Dock"]
        assert facts(kind="board", board=board["id"])["World"] == "default"
        assert facts(kind="model", model="Ports")["Draft"] == "1 change"


def test_a_preview_is_refused_a_ref_it_cannot_reach_and_another_persons_graph(
    client: TestClient, owner: dict[str, str], add_user: Callable[..., Account]
) -> None:
    other = _bearer(client, add_user("ada"))
    for graph in _stitched(client, owner, "neo4j"):
        missing = client.get(
            f"{graph}/preview", params={"kind": "type", "model": "Ports", "type": str(uuid4())}, headers=owner
        )
        no_refs = client.get(f"{graph}/preview", params={"kind": "board"}, headers=owner)
        theirs = client.get(f"{graph}/preview", params={"kind": "graph"}, headers=other)

        assert [r.status_code for r in (missing, no_refs, theirs)] == [404, 404, 404]


def test_a_graph_with_no_published_model_is_only_offered_a_new_graph(client: TestClient, owner: dict[str, str]) -> None:
    graph = _graph(client, owner, "neo4j", DATABASES["neo4j"], name="fresh")
    suggested = client.get("/api/me/search", params={"graph": "fresh"}, headers=owner).json()["suggested"]

    assert [(s["kind"], s["title"], s["place"]) for s in suggested] == [("new_graph", "New Graph", None)]
    assert graph


@pytest.mark.usefixtures("bucket", "air")
def test_upload_data_is_offered_until_the_graph_has_a_load(client: TestClient, owner: dict[str, str]) -> None:
    _model(client, owner)

    def kinds() -> list[str]:
        found = client.get("/api/me/search", params={"graph": "air"}, headers=owner).json()
        return [s["kind"] for s in found["suggested"]]

    offered = kinds()
    made = client.post(f"{GRAPH}/loads/upload", params=AIRPORT, content=AIRPORTS, headers=owner)

    assert made.is_success, made.text
    assert offered == ["upload_data", "new_graph"]
    assert kinds() == ["new_graph"]


def test_a_type_found_or_recent_carries_its_icon_and_any_other_item_none(
    client: TestClient, owner: dict[str, str]
) -> None:
    graph, v1 = _fleet(client, owner)  # Fleet: the node type Aircraft and the edge type FOLLOWS
    name = graph.rsplit("/", 1)[-1]
    aircraft = v1["node_types"][0]["key"]
    client.put(f"{graph}/models/Fleet/types/{aircraft}/icon", json={"icon": "plane"}, headers=owner)
    place = {"area": "model", "section": "type", "model": "Fleet", "type": "Aircraft"}
    assert client.put(f"{graph}/place", json=place, headers=owner).status_code == 204

    recent = client.get("/api/me/search", params={"graph": name}, headers=owner).json()["recent"]
    found = client.get("/api/me/search", params={"q": "f", "graph": name}, headers=owner).json()["results"]

    assert [(i["kind"], i["name"], i["icon"]) for i in recent] == [("type", "Aircraft", "plane")]
    assert {(r["kind"], r["name"], r["icon"]) for r in found} >= {
        ("type", "FOLLOWS", None),  # an edge type has none
        ("model", "Fleet", None),
    }
    aircraft_hit = client.get("/api/me/search", params={"q": "aircraft"}, headers=owner).json()["results"]
    assert [(r["kind"], r["icon"]) for r in aircraft_hit] == [("type", "plane")]
