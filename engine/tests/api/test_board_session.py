"""A board's session: the conversation that made it, read back as Made by, cleared and never removed.

Runs against ``neo4j`` with the Air Graph of ``test_assistant``; the rows are the real ones.
"""

import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from invana.backend.access.identity.models import Principal, User
from invana.backend.ai.preferences import delete_expired
from invana.backend.ai.sessions import Session, Turn, TurnState
from invana.backend.boards.boards import link_session, prune_versions
from invana.backend.boards.models import Board, BoardVersion
from invana.backend.graphs.graphs import Graph
from tests.api.test_assistant import LLM, _setup, airports  # noqa: F401 — the fixture
from tests.conftest import Account

SPEC = {
    "rows": [
        {
            "panels": [
                {
                    "id": "a",
                    "kind": "table",
                    "title": "A",
                    "source": {"kind": "plan", "plan": {"start": {"type": "Air.Airport"}}},
                }
            ]
        }
    ]
}


def _made(client: TestClient, add_user: Callable[..., Account]):
    """A person, their Graph, two boards, two sessions and one answered turn that ran a tool."""
    graph_url, headers, _ = _setup(client, add_user, default=False)
    state = client.app.state

    async def seed() -> dict:
        async with state.database.session() as s:
            user = await s.scalar(select(User).where(User.username == "grace"))
            graph = await s.scalar(select(Graph).where(Graph.name == "airways"))
            principal = Principal(user_id=user.id, username=user.username, via="test")
            boards = [
                Board(graph_id=graph.id, owner_id=user.id, title=t, spec=SPEC, world_id=None) for t in ("one", "two")
            ]
            sessions = [Session(user_id=user.id, graph_id=graph.id, llm=LLM, title=t) for t in ("Which airports?", "x")]
            s.add_all([*boards, *sessions])
            await s.flush()
            s.add(
                Turn(
                    session_id=sessions[0].id,
                    n=1,
                    question="Which airports?",
                    state=TurnState.ANSWERED,
                    tools=[
                        {
                            "name": "find_records",
                            "outcome": "ok",
                            "writes": False,
                            "rows": 3,
                            "took_ms": 4.0,
                            "arguments": {"q": "x"},
                            "came_back": "rows",
                            "llm_saw": "rows",
                            "went_in": "{}",
                            "summary": "x",
                        }
                    ],
                )
            )
            ids = {
                "user": user.id,
                "graph": graph.id,
                "boards": [b.id for b in boards],
                "sessions": [x.id for x in sessions],
            }
        async with state.database.session() as s:
            graph = await s.get(Graph, ids["graph"])
            made = {
                "first": await link_session(s, principal, graph, ids["boards"][0], ids["sessions"][0]),
                "second_board_same_session": await link_session(
                    s, principal, graph, ids["boards"][1], ids["sessions"][0]
                ),
                "linked_board_new_session": await link_session(
                    s, principal, graph, ids["boards"][0], ids["sessions"][1]
                ),
            }
        return {**ids, "link": made}

    return graph_url, headers, client.portal.call(seed)


@pytest.mark.usefixtures("airports")
def test_a_session_links_one_board_and_a_board_reads_back_its_question_its_tools_and_its_reads(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    graph, headers, made = _made(client, add_user)
    board = made["boards"][0]

    client.post(f"{graph}/boards/{board}/read", headers=headers)  # the panel may be refused; the read is recorded
    got = client.get(f"{graph}/boards/{board}/provenance", headers=headers)
    bare = client.get(f"{graph}/boards/{made['boards'][1]}/provenance", headers=headers).json()
    p = got.json()

    assert made["link"] == {"first": True, "second_board_same_session": False, "linked_board_new_session": False}
    assert (p["session_id"], p["llm"], p["cleared"]) == (str(made["sessions"][0]), LLM, False)
    assert [(t["question"], [x["name"] for x in t["tools"]]) for t in p["turns"]] == [
        ("Which airports?", ["find_records"])
    ]
    assert [r["by"] for r in p["reads"]] == ["grace"]
    assert (bare["session_id"], bare["turns"]) == (None, [])  # a board no question has touched


@pytest.mark.usefixtures("airports")
def test_deleting_a_boards_conversation_clears_its_text_and_the_sweep_never_removes_it(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    graph, headers, made = _made(client, add_user)
    board, state = made["boards"][0], client.app.state

    deleted = client.delete(f"/api/assistant/sessions/{made['sessions'][0]}", headers=headers)
    p = client.get(f"{graph}/boards/{board}/provenance", headers=headers).json()

    async def old_sweep() -> tuple[int, int]:
        async with state.database.session() as s:
            for t in await s.scalars(select(Turn)):
                t.created_at = datetime.now(UTC) - timedelta(days=400)
            for row in await s.scalars(select(Session)):
                row.created_at = datetime.now(UTC) - timedelta(days=400)
        async with state.database.session() as s:
            gone = await delete_expired(s, state.settings)
        async with state.database.session() as s:
            return (
                gone,
                await s.scalar(select(func.count()).select_from(Session)),
            )

    gone, sessions = client.portal.call(old_sweep)

    assert deleted.status_code == 204, deleted.text
    assert (p["cleared"], p["turns"][0]["question"]) == (True, "")
    assert [t["name"] for t in p["turns"][0]["tools"]] == ["find_records"]  # which tools ran is not text
    assert p["session_id"] == str(made["sessions"][0])
    assert (gone, sessions) == (1, 1)  # the board-less session expired and went; the board's stayed


@pytest.mark.usefixtures("airports")
def test_a_board_and_its_session_name_each_other_and_a_turn_on_another_board_is_refused(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    graph, headers, made = _made(client, add_user)
    (one, two), (linked, free) = made["boards"], made["sessions"]

    def ask(session: uuid.UUID, board: uuid.UUID):
        context = [{"kind": "board", "ref": str(board), "label": "a board"}]
        return client.post(
            f"/api/assistant/sessions/{session}/turns", json={"question": "x", "context": context}, headers=headers
        )

    boards = [client.get(f"{graph}/boards/{b}", headers=headers).json()["session_id"] for b in (one, two)]
    listed = client.get("/api/assistant/sessions", params={"graph": "airways"}, headers=headers).json()["sessions"]
    sessions = {s["id"]: s["board"] for s in listed}
    from_its_session = ask(linked, two)  # session one is board one's conversation
    from_a_free_session = ask(free, one)  # board one has its own conversation

    assert boards == [str(linked), None]
    assert sessions == {str(linked): str(one), str(free): None}
    for refused in (from_its_session, from_a_free_session):
        assert (refused.status_code, refused.json()["code"]) == (409, "assistant.board_conversation"), refused.text


@pytest.mark.usefixtures("airports")
def test_a_fork_reads_its_parents_turns_without_copying_them_and_clearing_the_parent_clears_them(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    graph, headers, made = _made(client, add_user)
    board, parent, state = made["boards"][0], made["sessions"][0], client.app.state

    forked = client.post(f"{graph}/boards/{board}/fork", headers=headers)
    fork = forked.json()
    read = client.get(f"/api/assistant/sessions/{fork['session_id']}", headers=headers).json()
    made_by = client.get(f"{graph}/boards/{fork['id']}/provenance", headers=headers).json()
    nowhere = client.post(f"{graph}/boards/{uuid.uuid4()}/fork", headers=headers)

    async def own_turns() -> int:
        async with state.database.session() as s:
            return await s.scalar(select(func.count()).select_from(Turn).where(Turn.session_id == fork["session_id"]))

    copied = client.portal.call(own_turns)
    client.delete(f"/api/assistant/sessions/{parent}", headers=headers)
    after = client.get(f"/api/assistant/sessions/{fork['session_id']}", headers=headers).json()

    assert forked.status_code == 201, forked.text
    assert (fork["title"], fork["spec"]["rows"][0]["panels"][0]["id"]) == ("one · fork", "a")
    assert (read["forked_from"], read["forked_at_turn"], read["board"]) == (str(parent), 1, fork["id"])
    assert [(t["session_id"], t["n"], t["question"]) for t in read["turns"]] == [(str(parent), 1, "Which airports?")]
    assert copied == 0  # the fork points at its parent's turns; nothing of them is copied
    assert made_by["forked_from"] == str(parent) and made_by["turns"][0]["session_id"] == str(parent)
    assert [t["question"] for t in after["turns"]] == [""]  # the parent's text cleared, the fork's view with it
    assert (nowhere.status_code, nowhere.json()["code"]) == (404, "board.not_found")


@pytest.mark.usefixtures("airports")
def test_a_fork_at_an_earlier_turn_takes_the_board_as_it_stood_then_and_a_turn_it_does_not_read_is_refused(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    graph, headers, made = _made(client, add_user)
    board, parent, state = made["boards"][0], made["sessions"][0], client.app.state
    later = {"rows": [{"panels": [{**SPEC["rows"][0]["panels"][0], "id": "b", "title": "B"}]}]}

    async def a_second_turn_that_changed_the_board() -> None:
        now = datetime.now(UTC)
        async with state.database.session() as s:
            s.add(BoardVersion(board_id=board, spec=SPEC, created_at=now - timedelta(minutes=3)))
            s.add(
                Turn(
                    session_id=parent,
                    n=2,
                    question="And B?",
                    state=TurnState.ANSWERED,
                    created_at=now - timedelta(minutes=2),
                )
            )
            s.add(BoardVersion(board_id=board, spec=later, created_at=now - timedelta(minutes=1)))
            (await s.get(Board, board)).spec = later

    client.portal.call(a_second_turn_that_changed_the_board)
    at_one = client.post(f"{graph}/boards/{board}/fork", json={"turn": 1}, headers=headers).json()
    at_last = client.post(f"{graph}/boards/{board}/fork", headers=headers).json()
    unread = client.post(f"{graph}/boards/{board}/fork", json={"turn": 5}, headers=headers)
    read = client.get(f"/api/assistant/sessions/{at_one['session_id']}", headers=headers).json()

    assert at_one["spec"]["rows"][0]["panels"][0]["id"] == "a"  # the board before turn 2 changed it
    assert at_last["spec"]["rows"][0]["panels"][0]["id"] == "b"
    assert (read["forked_at_turn"], [t["n"] for t in read["turns"]]) == (1, [1])
    assert (unread.status_code, unread.json()["code"]) == (422, "board.fork_turn")


@pytest.mark.usefixtures("airports")
def test_a_rename_retitles_and_the_sweep_keeps_the_versions_a_fork_can_take(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    graph, headers, made = _made(client, add_user)
    board, parent, state = made["boards"][0], made["sessions"][0], client.app.state
    renamed = client.patch(f"{graph}/boards/{board}", json={"title": "Hubs"}, headers=headers)
    blank = client.patch(f"{graph}/boards/{board}", json={"title": "  "}, headers=headers)
    spec = lambda panel: {"rows": [{"panels": [{**SPEC["rows"][0]["panels"][0], "id": panel}]}]}  # noqa: E731

    async def versions_around_a_second_turn_then_sweep() -> tuple[int, list[str]]:
        now = datetime.now(UTC)
        async with state.database.session() as s:
            for minutes, panel in ((5, "a"), (4, "a2"), (2, "b"), (1, "b2")):  # two in each gap
                s.add(BoardVersion(board_id=board, spec=spec(panel), created_at=now - timedelta(minutes=minutes)))
            s.add(
                Turn(
                    session_id=parent,
                    n=2,
                    question="B?",
                    state=TurnState.ANSWERED,
                    created_at=now - timedelta(minutes=3),
                )
            )
            (await s.get(Board, board)).spec = spec("b2")
        async with state.database.session() as s:
            gone = await prune_versions(s)
        async with state.database.session() as s:
            kept = await s.scalars(
                select(BoardVersion).where(BoardVersion.board_id == board).order_by(BoardVersion.created_at)
            )
            return gone, [v.spec["rows"][0]["panels"][0]["id"] for v in kept]

    gone, kept = client.portal.call(versions_around_a_second_turn_then_sweep)
    at_one = client.post(f"{graph}/boards/{board}/fork", json={"turn": 1}, headers=headers).json()

    assert (renamed.status_code, renamed.json()["title"]) == (200, "Hubs")
    assert blank.status_code == 422
    assert (gone, kept) == (2, ["a2", "b2"])  # the last before turn 2, and the last after it
    assert at_one["spec"]["rows"][0]["panels"][0]["id"] == "a2"
