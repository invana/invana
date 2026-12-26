"""Explore's boards: sources read in a World and recorded, the spec check, the owner, and the two assistant tools.

Runs against ``neo4j`` with the Ports and Hubs graph of ``test_queryplan``; the
World ``ports`` sees Ports alone, so a source on ``Hubs.Hub`` is refused in it.
"""

import json
from collections.abc import Callable
from datetime import datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient
from neo4j import GraphDatabase
from sqlalchemy import select

from invana.backend.access.identity.models import Principal, User
from invana.backend.ai.runtime import Context, _open_board
from invana.backend.ai.tools.registry import ToolRun, call
from invana.backend.core.errors import InvanaError
from invana.backend.graphs.graphs import Graph
from tests.api.test_ontology import NEO4J, _bearer
from tests.api.test_queryplan import _stitched
from tests.conftest import Account

PORTS = {"kind": "plan", "plan": {"start": {"type": "Ports.Port"}}}
HUBS = {"kind": "plan", "plan": {"start": {"type": "Hubs.Hub"}}}
SPEC = {
    "rows": [
        {"panels": [{"id": "ports", "kind": "canvas", "title": "Ports", "source": PORTS}], "fill": True},
        {"panels": [{"id": "hubs", "kind": "table", "title": "Hubs", "source": HUBS}], "height": 240},
    ]
}


@pytest.fixture
def admin(client: TestClient, add_user: Callable[..., Account]) -> dict[str, str]:
    return _bearer(client, add_user("grace"))


def _at(value: str) -> datetime:
    return datetime.fromisoformat(value)


def test_a_boards_sources_read_in_its_world_each_recorded_and_a_hidden_types_source_is_refused_on_its_panel(
    client: TestClient, admin: dict[str, str]
) -> None:
    for graph in _stitched(client, admin, "neo4j"):
        client.post(f"{graph}/worlds", json={"name": "ports", "models": ["Ports"]}, headers=admin)
        created = client.post(f"{graph}/boards", json={"title": "Ports and hubs", "spec": SPEC}, headers=admin)
        board = created.json()["id"]
        read = client.post(f"{graph}/boards/{board}/read", headers=admin).json()
        in_ports = client.post(f"{graph}/boards/{board}/read", params={"world": "ports"}, headers=admin).json()
        one = client.post(f"{graph}/boards/{board}/read", params={"panel": "hubs"}, headers=admin).json()
        log = client.get(f"{graph}/query-runs", headers=admin).json()
        dropped = client.delete(f"{graph}/worlds/ports", headers=admin)  # its usage folds into no World

        assert created.status_code == 201, created.text
        assert created.json()["world"] == {"id": None, "name": "default"}
        assert [(p["panel"], p["status"], len(p["nodes"])) for p in read["panels"]] == [
            ("ports", "ok", 2),
            ("hubs", "ok", 2),
        ]
        assert all(p["run_id"] and p["took_ms"] >= 0 and p["world"]["name"] == "default" for p in read["panels"])
        assert _at(read["read_at"]) == min(_at(p["read_at"]) for p in read["panels"])
        assert (_at(read["stale_at"]) - _at(read["read_at"])).total_seconds() == 15 * 60
        refused = in_ports["panels"][1]
        assert [p["status"] for p in in_ports["panels"]] == ["ok", "refused"]
        assert refused["issue"]["code"] == "plan.out_of_world" and refused["run_id"]
        assert in_ports["world"]["name"] == "ports" and refused["nodes"] == []
        assert [p["panel"] for p in one["panels"]] == ["hubs"]
        assert dropped.status_code == 204, dropped.text
        recorded = {r["id"]: r["status"] for r in log["runs"]}
        assert recorded[refused["run_id"]] == "refused"
        assert {r["id"]: r["world_id"] for r in log["runs"]}[refused["run_id"]] == in_ports["world"]["id"]
        assert all(recorded[p["run_id"]] == "ok" for p in read["panels"])


def test_a_map_places_hubs_by_their_geo_and_refuses_ports_without_one(
    client: TestClient, admin: dict[str, str]
) -> None:
    def map_of(source: dict[str, Any]) -> dict[str, Any]:
        return {"rows": [{"panels": [{"id": "map", "kind": "map", "title": "Where", "source": source}]}]}

    for graph in _stitched(client, admin, "neo4j"):
        hubs = client.post(f"{graph}/boards", json={"title": "Hubs", "spec": map_of(HUBS)}, headers=admin)
        ports = client.post(f"{graph}/boards", json={"title": "Ports", "spec": map_of(PORTS)}, headers=admin)
        read = client.post(f"{graph}/boards/{hubs.json()['id']}/read", headers=admin).json()

        assert hubs.status_code == 201, hubs.text
        placed = read["panels"][0]
        assert (placed["status"], len(placed["nodes"]), placed["unplaced"]) == ("ok", 2, 0)
        assert placed["geo"] == {"Hubs.Hub": {"lat": "lat", "lon": "lon"}}
        assert read["map_basemap"] == "themed"
        assert ports.status_code == 422, ports.text
        assert [i["code"] for i in ports.json()["issues"]] == ["board.bad_source"]
        assert "Ports.Port" in ports.json()["issues"][0]["message"]


def test_a_map_counts_every_node_it_cannot_place_whether_empty_out_of_range_or_not_a_number(
    client: TestClient, admin: dict[str, str]
) -> None:
    spec = {"rows": [{"panels": [{"id": "map", "kind": "map", "title": "Where", "source": HUBS}]}]}
    unplaceable = [
        {"iata": "EMPTY", "lon": 0.0},
        {"iata": "NORTH", "lat": 91.0, "lon": 0.0},
        {"iata": "EAST", "lat": 0.0, "lon": 180.5},
        {"iata": "TEXTLAT", "lat": "unknown", "lon": 0.0},
        {"iata": "TEXTLON", "lat": 0.0, "lon": "unknown"},
    ]
    # The limits of the range, and zero, are places.
    edges = [{"iata": "SOUTHEAST", "lat": -90.0, "lon": 180.0}, {"iata": "ZERO", "lat": 0.0, "lon": 0.0}]

    for graph in _stitched(client, admin, "neo4j"):
        with GraphDatabase.driver(NEO4J["uri"], auth=("neo4j", NEO4J["password"])) as driver:
            driver.execute_query("UNWIND $hubs AS hub CREATE (n:Hub) SET n = hub", hubs=unplaceable + edges)
        board = client.post(f"{graph}/boards", json={"title": "Hubs", "spec": spec}, headers=admin).json()["id"]
        read = client.post(f"{graph}/boards/{board}/read", headers=admin)

        assert read.status_code == 200, read.text
        placed = read.json()["panels"][0]
        assert (placed["status"], len(placed["nodes"])) == ("ok", 9), placed
        assert placed["unplaced"] == len(unplaceable)


def test_a_refused_spec_lists_every_issue_at_once_and_saves_nothing(client: TestClient, admin: dict[str, str]) -> None:
    for graph in _stitched(client, admin, "neo4j"):
        client.post(f"{graph}/worlds", json={"name": "ports", "models": ["Ports"]}, headers=admin)
        bad = {
            "rows": [
                {
                    "panels": [
                        {"id": "a", "kind": "pie"},
                        {
                            "id": "a",
                            "kind": "table",
                            "source": {"kind": "plan", "plan": {**PORTS["plan"], "world": "x"}},
                        },
                        {"id": "h", "kind": "record", "source": HUBS},
                        {"id": "n", "kind": "narrative", "source": PORTS},
                    ]
                }
            ]
        }
        refused = client.post(f"{graph}/boards", json={"title": "Bad", "world": "ports", "spec": bad}, headers=admin)
        empty = client.post(f"{graph}/boards", json={"title": "Empty", "spec": {"rows": []}}, headers=admin)

        assert refused.status_code == 422, refused.text
        assert refused.headers["content-type"].startswith("application/problem+json")
        assert sorted(i["code"] for i in refused.json()["issues"]) == [
            "board.bad_source",
            "board.bad_source",
            "board.duplicate_panel",
            "board.unknown_kind",
            "plan.out_of_world",
        ]
        assert refused.json()["code"] == refused.json()["issues"][0]["code"]
        assert (empty.status_code, empty.json()["code"]) == (422, "board.empty")
        assert client.get(f"{graph}/boards", headers=admin).json() == []


def test_only_the_owner_reaches_a_board_and_its_last_panel_is_not_removed(
    client: TestClient, admin: dict[str, str], add_user: Callable[..., Account]
) -> None:
    other = _bearer(client, add_user("ada"))
    for graph in _stitched(client, admin, "neo4j"):
        board = client.post(f"{graph}/boards", json={"title": "Mine", "spec": SPEC}, headers=admin).json()["id"]
        theirs = [
            client.get(f"{graph}/boards/{board}", headers=other),
            client.post(f"{graph}/boards/{board}/read", headers=other),
            client.delete(f"{graph}/boards/{board}", headers=other),
            client.delete(f"{graph}/boards/{board}/panels/hubs", headers=other),
        ]
        removed = client.delete(f"{graph}/boards/{board}/panels/hubs", headers=admin)
        last = client.delete(f"{graph}/boards/{board}/panels/ports", headers=admin)
        unknown = client.delete(f"{graph}/boards/{board}/panels/nope", headers=admin)
        listed = client.get(f"{graph}/boards", headers=admin).json()
        deleted = client.delete(f"{graph}/boards/{board}", headers=admin)

        assert [(r.status_code, r.json()["code"]) for r in theirs] == [(404, "not_found")] * 4  # not their Graph
        assert client.get(f"{graph}/boards", headers=other).status_code == 404
        assert removed.status_code == 200, removed.text
        assert [[p["id"] for p in r["panels"]] for r in removed.json()["spec"]["rows"]] == [["ports"]]
        assert (last.status_code, last.json()["code"]) == (422, "board.empty")
        assert (unknown.status_code, unknown.json()["code"]) == (422, "board.unknown_panel")
        assert [(b["title"], b["panels"], b["has_story"], b["read_at"]) for b in listed] == [("Mine", 1, False, None)]
        assert deleted.status_code == 204
        assert client.get(f"{graph}/boards/{board}", headers=admin).status_code == 404


def test_the_board_tools_answer_ids_never_values_and_a_patch_with_one_bad_op_changes_nothing(
    client: TestClient, admin: dict[str, str]
) -> None:
    state = client.app.state
    for graph in _stitched(client, admin, "neo4j"):
        client.post(f"{graph}/worlds", json={"name": "ports", "models": ["Ports"]}, headers=admin)

        async def tool(name: str, args: dict[str, Any], context: list[dict[str, Any]]) -> tuple[Any, list[dict]]:
            async with state.database.session() as session:
                user = await session.scalar(select(User).where(User.username == "grace"))
                g = await session.scalar(select(Graph).where(Graph.name == "plan-neo4j"))
            principal = Principal(user.id, user.username, "access_token")
            run = ToolRun(
                state.database,
                state.connector_pool,
                principal,
                state.settings,
                None,
                g.id,
                skills=frozenset({"boards"}),
            )
            run.context = context
            if name == "open_board":  # the board chip, as the runtime turns it into text for the LLM
                ctx = Context(state.database, state.connector_pool, state.settings, principal, None, g)
                async with state.database.session() as session:
                    return await _open_board(session, ctx, context), []
            try:
                result = await call(run, name, args)
            except InvanaError as error:
                return error.code, []
            return json.loads(result.text), result.blocks

        canvas = {"rows": [{"panels": [{"id": "ports", "kind": "canvas", "source": PORTS}]}]}
        made, made_blocks = client.portal.call(
            tool, "create_board", {"title": "Ports", "spec": canvas}, [{"kind": "world", "ref": "ports"}]
        )
        opened = [{"kind": "board", "ref": made["board"]}]
        table = {"id": "table", "kind": "table", "source": PORTS}
        bad, _ = client.portal.call(
            tool, "patch_board", {"ops": [{"op": "add", "panel": table}, {"op": "remove", "panel": "nope"}]}, opened
        )
        before = client.get(f"{graph}/boards/{made['board']}", headers=admin).json()
        good, good_blocks = client.portal.call(
            tool,
            "patch_board",
            {
                "ops": [
                    {"op": "add", "panel": table, "after": "ports"},
                    {"op": "change", "panel": "ports", "title": "P"},
                ]
            },
            opened,
        )
        after = client.get(f"{graph}/boards/{made['board']}", headers=admin).json()
        seen, _ = client.portal.call(tool, "open_board", {}, opened)

        assert made == {"board": made["board"], "world": "ports", "panels": ["ports"], "shown_to_the_person": True}
        assert made_blocks[0] | {"board": None} == {
            "kind": "board",
            "board": None,
            "title": "Ports",
            "action": "created",
            "added": ["ports"],
            "changed": [],
            "removed": [],
        }
        assert bad == "board.unknown_panel"
        assert [p["id"] for r in before["spec"]["rows"] for p in r["panels"]] == ["ports"]
        assert (good["added"], good["changed"], good["removed"]) == (["table"], ["ports"], [])
        assert good_blocks[0]["action"] == "patched"
        assert [[p["id"] for p in r["panels"]] for r in after["spec"]["rows"]] == [["ports", "table"]]
        assert seen.startswith(f"The open board {made['board']}, 'Ports', in the World ports: ")
        assert '"id":"table"' in seen.replace(" ", "")
        assert "LHR" not in json.dumps([made, good, seen])


def _story_spec() -> dict[str, Any]:
    count = {"kind": "aggregate", "plan": HUBS["plan"], "measures": [{"name": "n", "fn": "count"}]}
    return {
        "rows": [
            {
                "panels": [
                    {"id": "ports", "kind": "canvas", "title": "Ports", "source": PORTS},
                    {"id": "hubs", "kind": "table", "title": "Hubs", "source": HUBS},
                    {"id": "count", "kind": "metric", "title": "Hubs", "source": count},
                    {"id": "note", "kind": "narrative", "options": {"text": "Hubs."}},
                ]
            }
        ]
    }


def test_a_story_reads_its_references_and_lit_records_and_a_position_past_the_rows_is_gone(
    client: TestClient, admin: dict[str, str]
) -> None:
    steps = [
        {"id": "size", "caption": "There are {count.n} hubs.", "panel": "count"},
        {"id": "look", "caption": "Two ports.", "panel": "ports", "focus": {"rows": [1, 9]}, "camera": "focus"},
        {"id": "none", "caption": "Nothing there.", "panel": "hubs", "focus": {"rows": [9]}},
    ]
    for graph in _stitched(client, admin, "neo4j"):
        board = client.post(f"{graph}/boards", json={"title": "S", "spec": _story_spec()}, headers=admin).json()["id"]
        assert client.get(f"{graph}/boards/{board}/story", headers=admin).json()["code"] == "story.not_found"
        assert client.post(f"{graph}/boards/{board}/read", headers=admin).json()["story"] is None
        told = client.put(f"{graph}/boards/{board}/story", json={"title": "Tour", "steps": steps}, headers=admin)
        read = client.post(f"{graph}/boards/{board}/read", headers=admin).json()
        partial = client.post(f"{graph}/boards/{board}/read", params={"panel": "ports"}, headers=admin).json()
        ports = {n["id"] for n in next(p for p in read["panels"] if p["panel"] == "ports")["nodes"]}
        story = read["story"]

        assert told.status_code == 200, told.text
        assert client.get(f"{graph}/boards/{board}/story", headers=admin).json()["title"] == "Tour"
        assert [(s["step"], s["status"]) for s in story["steps"]] == [("size", "ok"), ("look", "ok"), ("none", "gone")]
        assert story["steps"][0]["refs"][0] | {"value": None} == {
            "ref": "count.n",
            "panel": "count",
            "value": None,
            "group": None,
            "status": "ok",
        }
        assert story["steps"][0]["refs"][0]["value"] == 2
        assert story["steps"][1]["lit"]["missing"] == 1 and set(story["steps"][1]["lit"]["ids"]) <= ports
        assert len(story["steps"][1]["lit"]["ids"]) == 1
        assert story["steps"][2]["lit"] == {"panel": "hubs", "ids": [], "missing": 1}
        assert partial["story"] is None
        assert client.delete(f"{graph}/boards/{board}/story", headers=admin).status_code == 204
        assert client.get(f"{graph}/boards/{board}/story", headers=admin).status_code == 404


def test_a_refused_story_lists_every_issue_and_a_patch_cannot_remove_a_panel_a_step_names(
    client: TestClient, admin: dict[str, str]
) -> None:
    bad = [
        {"id": "a", "caption": "Over 400 hubs, {count.n}, {nope.n}.", "panel": "ports", "camera": "fit"},
        {"id": "a", "caption": "x", "panel": "gone", "focus": {"rows": [1]}},
        {"id": "c", "caption": "x", "panel": "hubs", "camera": "fit"},
        {"id": "d", "caption": "x", "panel": "note", "focus": {"rows": [1]}},
        {"id": "e", "caption": "x", "panel": "ports", "camera": "focus"},
    ]
    for graph in _stitched(client, admin, "neo4j"):
        board = client.post(f"{graph}/boards", json={"title": "S", "spec": _story_spec()}, headers=admin).json()["id"]
        refused = client.put(f"{graph}/boards/{board}/story", json={"steps": bad}, headers=admin)
        empty = client.put(f"{graph}/boards/{board}/story", json={"steps": []}, headers=admin)
        client.put(
            f"{graph}/boards/{board}/story",
            json={"steps": [{"id": "s", "caption": "Hubs.", "panel": "hubs"}]},
            headers=admin,
        )
        removed = client.delete(f"{graph}/boards/{board}/panels/hubs", headers=admin)

        assert refused.status_code == 422, refused.text
        assert sorted(i["code"] for i in refused.json()["issues"]) == [
            "story.bad_camera",
            "story.bad_camera",
            "story.bad_focus",
            "story.bad_reference",
            "story.duplicate_step",
            "story.literal_number",
            "story.unknown_panel",
        ]
        assert empty.json()["code"] == "story.too_many_steps"
        assert (removed.status_code, removed.json()["code"]) == (422, "story.unknown_panel")
        assert len(client.get(f"{graph}/boards/{board}", headers=admin).json()["spec"]["rows"][0]["panels"]) == 4
