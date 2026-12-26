"""A board's session: the conversation that made it, read back as Made by, cleared and never removed.

Runs against ``neo4j`` with the Air Graph of ``test_assistant``; the rows are the real ones. The tests of approvals
and proposals ask the stand-in LLM of ``test_tool_modes``, which calls ``find_records`` every time.
"""

import json
import threading
import uuid
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from invana.backend.access.identity.models import Principal, User
from invana.backend.ai.preferences import delete_expired
from invana.backend.ai.proposals import Proposal, ProposalStep
from invana.backend.ai.sessions import Session, Turn, TurnState
from invana.backend.ai.tools.requests import ToolRequest
from invana.backend.boards.boards import link_session, prune_versions
from invana.backend.boards.models import Board, BoardVersion
from invana.backend.core.secrets import SecretBox
from invana.backend.graphs.graphs import Graph
from invana.backend.policies.models import RunStep, StandIn, StepText
from tests.api.test_assistant import IATA, LLM, NEO4J, _propose, _setup, airports  # noqa: F401 — the fixture
from tests.api.test_connections import _bearer
from tests.api.test_tool_modes import LLM as STAND_IN
from tests.api.test_tool_modes import _stream, ollama  # noqa: F401 — the fixture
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


def _asking(
    client: TestClient, add_user: Callable[..., Account], llm_url: str, **tabs: list[dict]
) -> tuple[str, dict, str, str, str]:
    """A board, and an agent whose job asks before ``find_records`` and that may propose model changes: the Graph's
    URL, the person's headers, the agent, the board and the board's session, which no question has reached yet.
    ``tabs`` replace the job's own."""
    owner = _bearer(client, add_user("grace"))
    graph = "/api/graphs/airways"
    db = client.post("/api/connections", json={"name": "db", "kind": "neo4j", "config": NEO4J}, headers=owner).json()
    client.post("/api/graphs", json={"name": "airways", "connection_id": db["id"]}, headers=owner)
    client.post(f"{graph}/models/draft-from-data", json={"name": "Air", "labels": ["airport"]}, headers=owner)
    assert client.post(f"{graph}/models/Air/publish", json={"note": "t"}, headers=owner).status_code == 200
    llm = client.post(
        "/api/connections", json={"name": "ollama", "kind": "ollama", "config": {"url": llm_url}}, headers=owner
    ).json()["id"]
    client.patch(f"/api/connections/{llm}/llms", json={"llms": {STAND_IN: {"in_use": True}}}, headers=owner)
    policy = client.post(
        "/api/policies",
        json={
            "name": "Asks",
            "models": [{"graph": "airways", "model": "Air", "default_level": "readable"}],
            "tools": [{"connection_id": None, "tool": "find_records", "mode": "ask"}],
            **tabs,
        },
        headers=owner,
    ).json()["id"]
    body = {"name": "Asker", "skills": ["graph.read", "model.propose"], "connection_id": llm, "llm": STAND_IN}
    agent = client.post("/api/agents", json=body, headers=owner).json()["id"]
    for attached in ({"connection_id": llm}, {"agent_id": agent}):  # the cap and the job
        client.post(f"/api/policies/{policy}/attachments", json=attached, headers=owner)
    session = client.post(
        "/api/assistant/sessions", json={"agent_id": agent, "graph": "airways"}, headers=owner
    ).json()["id"]

    async def a_board() -> str:
        async with client.app.state.database.session() as s:
            user = await s.scalar(select(User).where(User.username == "grace"))
            found = await s.scalar(select(Graph).where(Graph.name == "airways"))
            board = Board(graph_id=found.id, owner_id=user.id, title="one", spec=SPEC, world_id=None)
            s.add(board)
            await s.flush()
            return str(board.id)

    return graph, owner, agent, client.portal.call(a_board), session


def _asked(client: TestClient, headers: dict, session: str, board: str | None = None) -> dict:
    """Ask a question, on ``board`` when named; the request its turn now waits on."""
    context = [{"kind": "board", "ref": board, "label": "one"}] if board else []
    body = {"question": "Which airports?", "context": context}
    events = _stream(client, f"/api/assistant/sessions/{session}/turns", headers, body)
    assert events["done"][0]["state"] == "waiting", events
    return events["request"][0]


def _kept(client: TestClient, session: str) -> tuple[list[dict], str]:
    """What the database still holds of a session's approvals and proposals: each request's arguments, and the words
    of its proposals and their steps as one text."""
    key = client.app.state.settings.encryption_key

    async def read() -> tuple[list[dict], str]:
        async with client.app.state.database.session() as s:
            requests = await s.scalars(select(ToolRequest).where(ToolRequest.session_id == uuid.UUID(session)))
            arguments = [
                json.loads(SecretBox(key).decrypt(r.arguments)["arguments"]) if r.arguments else {} for r in requests
            ]
            words = []
            for p in await s.scalars(select(Proposal).where(Proposal.session_id == uuid.UUID(session))):
                words.append(p.summary)
                for step in await s.scalars(select(ProposalStep).where(ProposalStep.proposal_id == p.id)):
                    words.append([step.target, step.args, step.base, step.reason, step.result])
            return arguments, json.dumps(words)

    return client.portal.call(read)


@pytest.mark.usefixtures("airports")
def test_deleting_a_boards_conversation_removes_its_approvals_and_proposals_and_the_board_stays(
    client: TestClient,
    add_user: Callable[..., Account],
    ollama: str,  # noqa: F811 — the fixture
) -> None:
    graph, headers, agent, board, session = _asking(client, add_user, ollama)
    approved = _asked(client, headers, session, board)
    _stream(client, f"/api/assistant/requests/{approved['id']}/approve", headers, {"scope": "once"})
    denied = _asked(client, headers, session, board)
    _stream(client, f"/api/assistant/requests/{denied['id']}/deny", headers, {})
    told, blocks = client.portal.call(_propose, client, "grace", session, [IATA])

    async def answered_with_the_proposal() -> None:
        async with client.app.state.database.session() as s:
            turn = await s.scalar(select(Turn).where(Turn.session_id == uuid.UUID(session), Turn.n == 3))
            turn.state, turn.blocks = TurnState.ANSWERED, blocks

    client.portal.call(answered_with_the_proposal)
    other = client.post(
        "/api/assistant/sessions", json={"agent_id": agent, "graph": "airways"}, headers=headers
    ).json()["id"]
    elsewhere = _asked(client, headers, other)
    _stream(client, f"/api/assistant/requests/{elsewhere['id']}/approve", headers, {"scope": "once"})
    before = client.get("/api/assistant/requests", headers=headers).json()

    deleted = client.delete(f"/api/assistant/sessions/{session}", headers=headers)
    cards = client.get("/api/assistant/requests", headers=headers).json()
    proposal = client.get(f"/api/assistant/proposals/{told['proposal']}", headers=headers)
    late = client.post(f"/api/assistant/proposals/{told['proposal']}/steps/1/accept", headers=headers)
    arguments, words = _kept(client, session)
    stays = client.get(f"{graph}/boards/{board}", headers=headers)

    assert len(before) == 3, before
    assert deleted.status_code == 204, deleted.text
    assert [r["session_id"] for r in cards] == [other]  # no card of the deleted conversation; the other's stays
    assert all(a == {} for a in arguments), arguments
    assert "iata" not in words and "Change the model" not in words, words
    assert "iata" not in proposal.text and "Change the model" not in proposal.text, proposal.text
    assert late.status_code in (404, 409), late.text
    assert client.get(f"{graph}/models/Air/versions/2", headers=headers).status_code == 404  # nothing was applied
    assert (stays.status_code, stays.json()["session_id"], stays.json()["spec"]["rows"][0]["panels"][0]["id"]) == (
        200,
        session,
        "a",
    )


@pytest.mark.usefixtures("airports")
def test_deleting_a_boards_conversation_while_a_call_waits_leaves_nothing_to_approve(
    client: TestClient,
    add_user: Callable[..., Account],
    ollama: str,  # noqa: F811 — the fixture
) -> None:
    graph, headers, _, board, session = _asking(client, add_user, ollama)
    request = _asked(client, headers, session, board)

    deleted = client.delete(f"/api/assistant/sessions/{session}", headers=headers)
    cards = client.get("/api/assistant/requests", headers=headers).json()
    late = client.post(f"/api/assistant/requests/{request['id']}/approve", json={"scope": "once"}, headers=headers)
    arguments, _ = _kept(client, session)
    stays = client.get(f"{graph}/boards/{board}", headers=headers)

    async def turn() -> tuple[TurnState, bytes | None]:
        async with client.app.state.database.session() as s:
            row = await s.scalar(select(Turn).where(Turn.session_id == uuid.UUID(session)))
            return row.state, row.resume

    state, resume = client.portal.call(turn)

    assert deleted.status_code == 204, deleted.text
    assert cards == []
    assert late.status_code in (404, 409), late.text
    assert all(a == {} for a in arguments), arguments
    assert resume is None  # what the LLM had been sent is gone with the conversation
    assert state not in (TurnState.WAITING, TurnState.RUNNING)  # the board's conversation takes a new question
    assert (stays.status_code, stays.json()["session_id"]) == (200, session)


@pytest.fixture
def thinking(monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[str, list[Callable[[], None]]]]:
    """A stand-in for Ollama's API whose every answer calls three tools: ``find_records`` (DUB for the first question,
    SNN for the next), ``propose`` and ``read_model``. What is put in the list runs once, while it is thinking."""
    monkeypatch.setenv("INVANA_EGRESS_ALLOW", "127.0.0.1")
    meanwhile: list[Callable[[], None]] = []
    codes = iter(("DUB", "SNN"))

    class Stub(BaseHTTPRequestHandler):
        def _answer(self, body: dict) -> None:
            data = json.dumps(body).encode()
            self.send_response(200)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:
            answers = {"/api/version": {"version": "0.0.0"}, "/api/tags": {"models": [{"name": STAND_IN}]}}
            self._answer(answers.get(self.path, {"models": []}))

        def do_POST(self) -> None:
            self.rfile.read(int(self.headers.get("content-length", 0)))
            if self.path == "/api/show":
                self._answer({"capabilities": ["completion", "tools"]})
                return
            called = [
                ("find_records", {"model": "Air", "type": "airport", "where": {"code": next(codes)}}),
                ("propose", {"summary": "Change the model", "steps": [IATA]}),
                ("read_model", {"model": "Air"}),
            ]
            if meanwhile:
                meanwhile.pop()()
            calls = [{"function": {"name": name, "arguments": arguments}} for name, arguments in called]
            message = {"role": "assistant", "content": "", "tool_calls": calls}
            self._answer({"message": message, "done_reason": "stop", "prompt_eval_count": 5, "eval_count": 3})

        def log_message(self, *_: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Stub)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}", meanwhile
    server.shutdown()
    server.server_close()


@pytest.mark.usefixtures("airports")
@pytest.mark.parametrize("asked_again", [False, True])
def test_deleting_a_boards_conversation_while_the_llm_thinks_keeps_nothing_of_that_question_only(
    client: TestClient,
    add_user: Callable[..., Account],
    thinking: tuple[str, list[Callable[[], None]]],
    asked_again: bool,
) -> None:
    url, meanwhile = thinking
    graph, headers, _, board, session = _asking(
        client,
        add_user,
        url,
        fields=[{"graph": "airways", "target": "Air.airport.name", "level": "masked"}],
        tools=[{"connection_id": None, "tool": "read_model", "mode": "ask"}],
    )
    deleted: list[int] = []

    def delete_it() -> None:
        deleted.append(client.delete(f"/api/assistant/sessions/{session}", headers=headers).status_code)
        if asked_again:
            _asked(client, headers, session, board)

    meanwhile.append(delete_it)
    body = {"question": "Where is Dublin?", "context": [{"kind": "board", "ref": board, "label": "one"}]}
    events = _stream(client, f"/api/assistant/sessions/{session}/turns", headers, body)
    box = SecretBox(client.app.state.settings.encryption_key)

    async def read() -> tuple[Turn, dict[str, list[int]], list[str]]:
        async with client.app.state.database.session() as s:
            of = uuid.UUID(session)
            kept = {
                "requests": select(Turn.n).join(ToolRequest, ToolRequest.turn_id == Turn.id),
                "proposals": select(Turn.n).join(Proposal, Proposal.turn_id == Turn.id),
                "texts": select(RunStep.turn_n).join(StepText, StepText.step_id == RunStep.id).distinct(),
            }
            turns = {name: list(await s.scalars(query)) for name, query in kept.items()}
            values = await s.scalars(select(StandIn.value).where(StandIn.session_id == of))
            first = await s.scalar(select(Turn).where(Turn.session_id == of, Turn.n == 1))
            return first, turns, [box.decrypt(v)["value"] for v in values]

    first, turns, stand_ins = client.portal.call(read)
    stays = client.get(f"{graph}/boards/{board}", headers=headers)

    assert deleted == [204]
    # its tools did run after the delete, and each left something to clear
    assert [(s["name"], s["outcome"]) for s in events["step"]] == [("find_records", "ok"), ("propose", "ok")]
    assert "AIRPORT_NAME_1" in events["step"][0]["llm_saw"] and len(events["request"]) == 1
    assert (first.question, first.context, first.blocks, first.resume) == ("", [], [], None)
    assert [(t["name"], t["arguments"], t["went_in"], t["came_back"], t["llm_saw"]) for t in first.tools] == [
        ("find_records", {}, "", "", ""),
        ("propose", {}, "", "", ""),
    ]
    assert (first.state, first.tokens_in, first.tokens_out) == (TurnState.STOPPED, 5, 3)  # its counts stay
    newer = [2] if asked_again else []
    assert turns == {"requests": newer, "proposals": newer, "texts": newer}
    assert stand_ins == (["Shannon"] if asked_again else [])
    assert (stays.status_code, stays.json()["session_id"]) == (200, session)
