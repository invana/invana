"""Places and Home: a put starts or continues a visit, Home lists the caller's own, and a bad place is refused.

Runs against ``neo4j`` with the Ports and Hubs graph of ``test_queryplan``.
"""

# ruff: noqa: RUF001, RUF003 — labels are joined with ›, as Studio's breadcrumb is

from collections.abc import Callable
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from tests.api.test_boards import SPEC
from tests.api.test_ontology import _bearer, _graph
from tests.api.test_queryplan import DATABASES, _stitched
from tests.conftest import Account


@pytest.fixture
def owner(client: TestClient, add_user: Callable[..., Account]) -> dict[str, str]:
    return _bearer(client, add_user("grace"))


def _backdate(client: TestClient, hours: int) -> None:
    """Move every place's last put and every publish ``hours`` back, as if the visit ended then."""

    async def run() -> None:
        async with client.app.state.database.session() as session:
            back = {"h": hours}
            await session.execute(
                text("UPDATE user_places SET visited_at = visited_at - make_interval(hours => :h)"), back
            )
            await session.execute(
                text("UPDATE ontology_model_versions SET published_at = published_at - make_interval(hours => :h)"),
                back,
            )

    client.portal.call(run)


def test_a_returning_user_sees_their_place_boards_drafts_and_what_was_published_since_their_last_visit(
    client: TestClient, owner: dict[str, str]
) -> None:
    empty = client.get("/api/me/home", headers=owner).json()
    for graph in _stitched(client, owner, "neo4j"):
        name = graph.rsplit("/", 1)[-1]
        board = client.post(f"{graph}/boards", json={"title": "Ports and hubs", "spec": SPEC}, headers=owner).json()
        client.post(f"{graph}/boards/{board['id']}/read", headers=owner)
        put = client.put(
            f"{graph}/place", json={"area": "explore", "section": "board", "board": board["id"]}, headers=owner
        )
        first = client.get(f"{graph}/place", headers=owner).json()
        _backdate(client, 2)
        client.put(
            f"{graph}/place", json={"area": "model", "section": "type", "model": "Ports", "type": "Port"}, headers=owner
        )
        client.post(f"{graph}/models/Ports/draft", headers=owner)
        client.post(f"{graph}/models/Ports/draft/node-types", json={"name": "Dock", "properties": []}, headers=owner)
        client.post(f"{graph}/models/Hubs/draft", headers=owner)
        gate = {"name": "Gate", "properties": [{"name": "code", "key": True}]}
        client.post(f"{graph}/models/Hubs/draft/node-types", json=gate, headers=owner)  # v2 stages a change
        client.post(f"{graph}/models/Hubs/publish", json={"note": "same"}, headers=owner)
        place = client.get(f"{graph}/place", headers=owner).json()
        home = client.get("/api/me/home", headers=owner).json()
        counted = client.get(graph, headers=owner).json()

        assert (empty["continue"], empty["returning"], empty["graphs"]) == (None, False, [])
        assert put.status_code == 204, put.text
        assert (first["label"], first["board"], first["since"]) == ("Explore › Ports and hubs", board["id"], None)
        assert (place["section"], place["label"], place["type"]["name"]) == ("type", "Model › Ports › Port", "Port")
        assert datetime.fromisoformat(place["since"]) < datetime.fromisoformat(place["visited_at"]) - timedelta(hours=1)
        assert home["returning"] and home["continue"]["graph"] == name
        assert home["continue"]["place"]["label"] == "Model › Ports › Port"
        assert [(g["name"], g["connection_kind"]) for g in home["graphs"]] == [(name, "neo4j")]
        assert home["graphs"][0]["last_read_at"] is not None
        assert [(b["title"], b["world"]["name"]) for b in home["boards"]] == [("Ports and hubs", "default")]
        assert [(d["model"], d["changes"]) for d in home["drafts"]] == [("Ports", 1)]
        assert (counted["drafts"], counted["staged"]) == (1, 1)  # Hubs' published draft no longer counts
        assert [(c["kind"], c["title"], c["detail"]) for c in home["changed"]] == [
            ("published", "Hubs v2 published", "same")
        ]


def test_a_bad_place_is_refused_and_a_deleted_board_reads_as_explore(
    client: TestClient, owner: dict[str, str], add_user: Callable[..., Account]
) -> None:
    analyst = _bearer(client, add_user("ada"))
    for graph in _stitched(client, owner, "neo4j"):
        client.post(f"{graph}/worlds", json={"name": "ports", "models": ["Ports"]}, headers=owner)
        board = client.post(f"{graph}/boards", json={"title": "Mine", "spec": SPEC}, headers=owner).json()["id"]
        refused = [
            client.put(f"{graph}/place", json={"area": "model", "section": "board", "board": board}, headers=owner),
            client.put(f"{graph}/place", json={"area": "explore", "section": "board"}, headers=owner),
            client.put(f"{graph}/place", json={"area": "explore", "section": "board", "board": board}, headers=analyst),
            client.put(
                f"{graph}/place", json={"area": "explore", "section": "explore", "world": "ports"}, headers=analyst
            ),
        ]
        client.put(f"{graph}/place", json={"area": "explore", "section": "board", "board": board}, headers=owner)
        client.delete(f"{graph}/boards/{board}", headers=owner)
        place = client.get(f"{graph}/place", headers=owner).json()

        assert [(r.status_code, r.json()["code"]) for r in refused] == [
            (422, "place.invalid"),
            (422, "place.invalid"),
            (404, "not_found"),
            (404, "not_found"),
        ]
        assert client.get(f"{graph}/place", headers=analyst).status_code == 404
        assert (place["section"], place["board"], place["label"]) == ("explore", None, "Explore")


def test_setup_reads_what_exists_and_counts_a_board_last(client: TestClient, owner: dict[str, str]) -> None:
    none = client.get("/api/me/setup", headers=owner).json()
    for graph in _stitched(client, owner, "neo4j"):
        before = client.get(f"{graph}/setup", headers=owner).json()
        mine = client.get("/api/me/setup", headers=owner).json()
        client.post(f"{graph}/boards", json={"title": "Ports and hubs", "spec": SPEC}, headers=owner)
        after = client.get(f"{graph}/setup", headers=owner).json()
        missing = client.get("/api/graphs/nope/setup", headers=owner)

        assert (none["graph"], none["done"], none["total"]) == (None, 0, 4)
        assert not any(step["done"] for step in none["steps"])
        assert [(s["key"], s["done"]) for s in before["steps"]] == [
            ("connect", True),
            ("model", True),
            ("publish", True),
            ("board", False),
        ]
        assert (before["done"], before["steps"][3]["at"]) == (3, None)
        assert mine["graph"] == graph.rsplit("/", 1)[-1] and mine["done"] == 3
        assert (after["done"], after["total"]) == (4, 4) and after["steps"][3]["at"] is not None
        assert missing.status_code == 404


def test_each_done_step_says_what_made_it_done_and_a_gone_fact_reads_undone(
    client: TestClient, owner: dict[str, str]
) -> None:
    for graph in _stitched(client, owner, "neo4j"):
        stats = '{"figures": [{"key": "nodes", "label": "Nodes", "value": 12}], "read_at": "2026-01-01T00:00:00Z"}'

        async def read(figures: str = stats) -> None:
            async with client.app.state.database.session() as session:
                await session.execute(text("UPDATE connections SET last_stats = CAST(:s AS jsonb)"), {"s": figures})

        client.portal.call(read)
        board = client.post(f"{graph}/boards", json={"title": "Ports and hubs", "spec": SPEC}, headers=owner).json()
        steps = {s["key"]: s["detail"] for s in client.get(f"{graph}/setup", headers=owner).json()["steps"]}
        client.delete(f"{graph}/boards/{board['id']}", headers=owner)
        gone = client.get(f"{graph}/setup", headers=owner).json()["steps"][3]

        assert steps["connect"] == "Connection plan-neo4j-db · 12 nodes read"
        assert steps["model"].startswith("Ports · v1 draft · ") and steps["model"].endswith(" read")
        assert steps["publish"] in ("Ports v1 published", "Hubs v1 published")
        assert steps["board"] == "Ports and hubs"
        assert (gone["done"], gone["at"], gone["detail"]) == (False, None, None)


def test_a_connection_not_yet_read_is_named_and_an_undone_step_has_no_detail(
    client: TestClient, owner: dict[str, str]
) -> None:
    graph = _graph(client, owner, "neo4j", DATABASES["neo4j"], name="fresh")
    steps = client.get(f"{graph}/setup", headers=owner).json()["steps"]

    assert (steps[0]["done"], steps[0]["detail"]) == (True, "Connection fresh-db")
    assert [(s["done"], s["detail"]) for s in steps[1:]] == [(False, None)] * 3
