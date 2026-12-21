"""The assistant: its read tools as the person asking, a turn streamed against a real LLM, and its refusals.

Runs against ``neo4j`` (two airports in one published model), the read tests also against ``tinkergraph``,
and ``ollama`` (``qwen2.5:0.5b``, which takes tools; ``all-minilm``, which takes none). A 0.5B LLM samples:
now and then it answers without calling a tool, so the streamed turn is asked a few times; the stream, the
saved turn and its tokens are what is under test.
"""

import json
import os
import uuid
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from gremlin_python.driver.driver_remote_connection import DriverRemoteConnection
from gremlin_python.process.anonymous_traversal import traversal
from neo4j import GraphDatabase
from sqlalchemy import select

from invana.backend.access.identity.models import Principal, User
from invana.backend.ai import runtime
from invana.backend.ai.preferences import AssistantPreferences, delete_expired
from invana.backend.ai.proposals import Proposal, ProposalStep, StepState
from invana.backend.ai.runtime import Context, begin
from invana.backend.ai.sessions import Session, Turn, TurnState, fail_stale_turns
from invana.backend.ai.tools.registry import BUILTINS, SKILLS, ToolRun, call
from invana.backend.connectors.connections import Connection
from invana.backend.core.errors import InvanaError, ValidationFailed
from invana.backend.core.secrets import SecretBox
from invana.backend.graphs.graphs import Graph
from invana.backend.ontology.models.store import actives
from invana.backend.policies.compiled import Reach, compile_reach, graph_view, load_policy
from invana.backend.policies.gateway import Gateway
from tests.conftest import Account

NEO4J = {"uri": os.environ.get("INVANA_TEST_NEO4J_URI", "bolt://localhost:7688"), "password": "testpassword"}
GREMLIN = {"url": os.environ.get("INVANA_TEST_GREMLIN_URL", "ws://localhost:8183/gremlin")}
OLLAMA = os.environ.get("INVANA_TEST_OLLAMA_URL", "http://127.0.0.1:11435")
LLM = "qwen2.5:0.5b"
SESSIONS = "/api/assistant/sessions"


@pytest.fixture(autouse=True)
def loopback(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INVANA_EGRESS_ALLOW", "127.0.0.1")


@pytest.fixture
def airports() -> Iterator[None]:
    """Two airports in the test Neo4j; afterwards no node, constraint or index the publish made is left."""
    with GraphDatabase.driver(NEO4J["uri"], auth=("neo4j", NEO4J["password"])) as driver:

        def wipe() -> None:
            driver.execute_query("MATCH (n) DETACH DELETE n")
            for record in driver.execute_query("SHOW CONSTRAINTS YIELD name").records:
                driver.execute_query(f"DROP CONSTRAINT `{record['name']}` IF EXISTS")
            for record in driver.execute_query("SHOW INDEXES YIELD name, type WHERE type <> 'LOOKUP'").records:
                driver.execute_query(f"DROP INDEX `{record['name']}` IF EXISTS")

        wipe()
        driver.execute_query(
            "CREATE (:airport {code: 'DUB', name: 'Dublin'}), (:airport {code: 'SNN', name: 'Shannon'})"
        )
        yield
        wipe()


@pytest.fixture
def gremlin_airports() -> Iterator[None]:
    """The same two airports in the test TinkerGraph; afterwards the graph is empty."""
    connection = DriverRemoteConnection(GREMLIN["url"], "g")
    g = traversal().with_(connection)
    g.V().drop().iterate()
    for code, name in (("DUB", "Dublin"), ("SNN", "Shannon")):
        g.add_v("airport").property("code", code).property("name", name).iterate()
    yield
    g.V().drop().iterate()
    connection.close()


@pytest.fixture(params=["neo4j", "tinkergraph"])
def graphdb(request: pytest.FixtureRequest) -> tuple[str, dict]:
    """The kind and config of a graph holding the two airports: Cypher, then Gremlin."""
    if request.param == "neo4j":
        request.getfixturevalue("airports")
        return "neo4j", NEO4J
    request.getfixturevalue("gremlin_airports")
    return "tinkergraph", GREMLIN


def _bearer(client: TestClient, account: Account) -> dict[str, str]:
    response = client.post("/api/auth/login", json={"username": account.username, "password": account.password})
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _setup(
    client: TestClient,
    add_user: Callable[..., Account],
    *,
    default: bool = True,
    graphdb: tuple[str, dict] = ("neo4j", NEO4J),
) -> tuple[str, dict, dict]:
    """A Graph with the model Air (airport) published, Ollama's LLM in use and capped by Metadata only, and the
    assistant default set."""
    admin = _bearer(client, add_user("grace"))
    kind, config = graphdb
    db = client.post(
        "/api/connections", json={"name": "airways-db", "kind": kind, "config": config}, headers=admin
    ).json()
    client.post("/api/graphs", json={"name": "airways", "connection_id": db["id"]}, headers=admin)
    graph = "/api/graphs/airways"
    client.post(f"{graph}/models/draft-from-data", json={"name": "Air", "labels": ["airport"]}, headers=admin)
    assert client.post(f"{graph}/models/Air/publish", json={"note": "test"}, headers=admin).status_code == 200
    llm = client.post(
        "/api/connections", json={"name": "ollama", "kind": "ollama", "config": {"url": OLLAMA}}, headers=admin
    ).json()
    client.patch(f"/api/connections/{llm['id']}/llms", json={"llms": {LLM: {"in_use": True}}}, headers=admin)
    starter = client.get("/api/policies", headers=admin).json()[0]["id"]  # a new provider sees nothing until capped
    client.post(f"/api/policies/{starter}/attachments", json={"connection_id": llm["id"]}, headers=admin)
    if default:
        pick = {"assistant": {"connection_id": llm["id"], "llm": LLM}}
        assert client.put("/api/llm-defaults", json=pick, headers=admin).status_code == 200
    return graph, admin, admin


def _builtin(client: TestClient, headers: dict, key: str = "explore") -> str:
    """The id of the person's built-in ``key``."""
    return next(a["id"] for a in client.get("/api/agents", headers=headers).json() if a["builtin_key"] == key)


def _start(client: TestClient, headers: dict, agent: str | None = None, graph: str | None = "airways") -> Any:
    """Start a session run by ``agent``, Explore when left out, in ``graph``."""
    body = {"agent_id": agent or _builtin(client, headers), "graph": graph}
    return client.post(SESSIONS, json=body, headers=headers)


def _events(client: TestClient, url: str, headers: dict, question: str) -> list[tuple[str, dict]]:
    events = []
    with client.stream("POST", url, json={"question": question}, headers=headers) as response:
        assert response.status_code == 200, response.read()
        kind = ""
        for line in response.iter_lines():
            if line.startswith("event: "):
                kind = line[7:]
            elif line.startswith("data: "):
                events.append((kind, json.loads(line[6:])))
    return events


def test_the_tools_answer_the_llm_schema_and_counts_and_never_a_record_value(
    client: TestClient, add_user: Callable[..., Account], graphdb: tuple[str, dict]
) -> None:
    _setup(client, add_user, graphdb=graphdb)
    state = client.app.state

    async def as_analyst(name: str, args: dict) -> tuple[str, list[dict]]:
        async with state.database.session() as session:
            user = await session.scalar(select(User).where(User.username == "grace"))
            graph = await session.scalar(select(Graph).where(Graph.name == "airways"))
        principal = Principal(user.id, user.username, "access_token")
        run = ToolRun(
            state.database, state.connector_pool, principal, state.settings, None, graph.id, skills=frozenset(SKILLS)
        )
        result = await call(run, name, args)
        return result.text, result.blocks

    overview, _ = client.portal.call(as_analyst, "read_global_model", {})
    typed, _ = client.portal.call(as_analyst, "read_type", {"model": "Air", "type": "airport"})
    found, blocks = client.portal.call(as_analyst, "find_records", {"model": "Air", "type": "airport", "q": "Dub"})
    missing, _ = client.portal.call(as_analyst, "read_model", {"model": "Air"})

    assert json.loads(overview)["models"][0]["node_types"] == ["airport(code, name)"]
    assert json.loads(typed)["records"] == 2
    assert json.loads(found) == {
        "total": 1,
        "columns": ["code", "name"],
        "rows": [{"code": "DUB", "name": "Dublin"}],  # no turn, no policy: read as the person
        "more": False,
    }
    assert blocks == [{"kind": "filters", "model": "Air", "type": "airport", "where": {}, "q": "Dub", "total": 1}]
    for text in (overview, typed, missing):
        assert "Dublin" not in text and "DUB" not in text and "SNN" not in text


def test_the_starter_reaches_a_graph_made_after_it_and_a_policy_naming_models_does_not(
    client: TestClient, add_user: Callable[..., Account], airports: None, gremlin_airports: None
) -> None:
    _, admin, _ = _setup(client, add_user)  # Ollama capped by Metadata only
    model_agent = _builtin(client, admin, "model")  # the built-ins exist before the later Graph
    named = client.post(
        "/api/policies",
        json={"name": "Airways only", "models": [{"graph": "airways", "model": "Air", "default_level": "readable"}]},
        headers=admin,
    ).json()["id"]
    db = client.post(
        "/api/connections", json={"name": "later-db", "kind": "tinkergraph", "config": GREMLIN}, headers=admin
    )
    client.post("/api/graphs", json={"name": "later", "connection_id": db.json()["id"]}, headers=admin)
    client.post("/api/graphs/later/models/draft-from-data", json={"name": "Air", "labels": ["airport"]}, headers=admin)
    assert client.post("/api/graphs/later/models/Air/publish", json={"note": "t"}, headers=admin).status_code == 200
    state = client.app.state

    async def models_seen(graph_name: str) -> list[str]:
        async with state.database.session() as session:
            user = await session.scalar(select(User).where(User.username == "grace"))
            graph = await session.scalar(select(Graph).where(Graph.name == graph_name))
            ollama = await session.scalar(select(Connection).where(Connection.name == "ollama"))
            reach = await compile_reach(session, agent_id=uuid.UUID(model_agent), destination=ollama, graph=graph)
        principal = Principal(user.id, user.username, "access_token")
        run = ToolRun(
            state.database, state.connector_pool, principal, state.settings, None, graph.id, reach=reach,
            skills=frozenset(SKILLS),
        )  # fmt: skip
        return [m["model"] for m in json.loads((await call(run, "read_global_model", {})).text)["models"]]

    later_by_starter = client.portal.call(models_seen, "later")
    ollama = next(c["id"] for c in client.get("/api/connections", headers=admin).json() if c["name"] == "ollama")
    client.post(f"/api/policies/{named}/attachments", json={"connection_id": ollama}, headers=admin)

    assert later_by_starter == ["Air"]  # the job and the cap are both the starter: every Graph, made later too
    assert client.portal.call(models_seen, "later") == []  # the cap names airways' Air only
    assert client.portal.call(models_seen, "airways") == ["Air"]


def test_a_question_streams_its_tool_steps_and_answer_and_the_turn_is_kept(
    client: TestClient, add_user: Callable[..., Account], graphdb: tuple[str, dict]
) -> None:
    _, _, analyst = _setup(client, add_user, graphdb=graphdb)
    at = SESSIONS

    for _ in range(4):
        started = _start(client, analyst)
        assert started.status_code == 201, started.text
        session = started.json()
        events = _events(
            client, f"{at}/{session['id']}/turns", analyst, "Call read_global_model, then name the models."
        )
        if any(kind == "step" for kind, _ in events):
            break
    kept = client.get(f"{at}/{session['id']}", headers=analyst).json()
    listed = client.get(at, params={"graph": "airways"}, headers=analyst).json()["sessions"]

    kinds = [kind for kind, _ in events]
    done = events[-1][1]
    assert kinds[0] == "step" and kinds[-1] == "done" and "block" in kinds
    assert events[0][1]["outcome"] == "ok"
    assert done["state"] == "answered" and done["tokens_in"] > 0 and done["tokens_out"] > 0
    assert (session["llm"], session["connection"]) == (LLM, "ollama")
    assert kept["title"] == "Call read_global_model, then name the models."
    assert [(t["n"], t["state"]) for t in kept["turns"]] == [(1, "answered")]
    assert kept["turns"][0]["tools"][0]["name"] == events[0][1]["name"]
    assert listed[0]["id"] == session["id"]
    step = events[0][1]
    assert step["writes"] is False and step["llm_chars"] > 0 and step["result"] and step["llm_saw"]
    assert step["started_ms"] >= 0 and kept["turns"][0]["tools"][0]["started_ms"] == step["started_ms"]
    rounds = kept["turns"][0]["rounds"]
    assert len(rounds) >= 2 and rounds[0]["tool_calls"] >= 1 and rounds[-1]["tool_calls"] == 0
    assert all(r["took_ms"] > 0 for r in rounds) and rounds[0]["started_ms"] < step["started_ms"]
    assert step["round"] == rounds[0]["round"]  # the call belongs to the converse that asked for it
    report = kept["turns"][0]["report"]
    assert report["calls"] == len(kept["turns"][0]["tools"]) and report["failed"] == 0 and report["approved"] == 0
    assert report["tokens"] == {"in": done["tokens_in"], "out": done["tokens_out"]}
    assert report["connections"][0]["name"] == "ollama"
    made = client.get("/api/access/tool-calls", headers=analyst).json()["calls"]
    through = [client.get(f"/api/access/tool-calls/{c['id']}", headers=analyst).json() for c in made]
    thought = [c for c in through if c["llm"] == LLM]
    assert thought and all(c["through"] == "assistant" for c in thought)
    assert {(c["session_id"], c["turn_n"]) for c in thought} == {(session["id"], 1)}  # Open the run needs these


def test_a_person_lists_their_sessions_in_every_graph_with_counters_and_never_another_persons(
    client: TestClient, add_user: Callable[..., Account], airports: None
) -> None:
    _, _, analyst = _setup(client, add_user, default=False)
    bob = _bearer(client, add_user("bob"))
    state = client.app.state

    async def seed() -> None:
        async with state.database.session() as session:
            ada = await session.scalar(select(User).where(User.username == "grace"))
            grace = await session.scalar(select(User).where(User.username == "bob"))
            graph = await session.scalar(select(Graph).where(Graph.name == "airways"))
            ok, bad = {"outcome": "ok", "took_ms": 10.0}, {"outcome": "denied_by_world", "took_ms": 2.0}
            mine = Session(user_id=ada.id, graph_id=graph.id, llm=LLM, title="Heathrow")
            theirs = Session(user_id=grace.id, graph_id=graph.id, llm=LLM, title="Secret")
            session.add_all([mine, theirs])
            await session.flush()
            session.add_all(
                [
                    Turn(
                        session_id=mine.id,
                        n=1,
                        question="a",
                        state=TurnState.ANSWERED,
                        tools=[ok, bad],
                        tokens_in=100,
                        tokens_out=10,
                        took_ms=900.0,
                    ),
                    Turn(
                        session_id=mine.id,
                        n=2,
                        question="b",
                        state=TurnState.STOPPED,
                        tools=[ok],
                        tokens_in=50,
                        tokens_out=5,
                        took_ms=400.0,
                    ),
                    Turn(session_id=theirs.id, n=1, question="c", state=TurnState.ANSWERED, tools=[ok]),
                ]
            )

    client.portal.call(seed)
    page = client.get("/api/assistant/sessions", headers=analyst).json()
    failing = client.get("/api/assistant/sessions", params={"failed": True, "graph": "airways"}, headers=analyst).json()
    answered = client.get("/api/assistant/sessions", params={"state": "answered"}, headers=analyst).json()
    elsewhere = client.get("/api/assistant/sessions", params={"graph": "nowhere"}, headers=analyst).json()
    paged = client.get("/api/assistant/sessions", params={"offset": 1}, headers=analyst).json()
    everyone = client.get("/api/assistant/sessions", headers=bob).json()

    row = page["sessions"][0]
    assert page["total"] == 1 and row["title"] == "Heathrow" and row["graph"] == "airways"
    assert (row["turns"], row["calls"], row["failed"], row["tokens_in"], row["tokens_out"]) == (2, 3, 1, 150, 15)
    assert row["state"] == "stopped" and row["took_ms"] >= 400 and row["last_turn_at"]
    assert failing["total"] == 1 and answered["total"] == 0 and elsewhere["total"] == 0
    assert (page["graphs"], page["llms"]) == (["airways"], [LLM]) and elsewhere["graphs"] == ["airways"]
    assert paged["sessions"] == [] and paged["total"] == 1
    assert [s["title"] for s in everyone["sessions"]] == ["Secret"]  # a person lists their own, never another's


def test_the_gap_before_a_turn_splits_into_the_persons_approval_and_idle(
    client: TestClient, add_user: Callable[..., Account], airports: None
) -> None:
    _, _, analyst = _setup(client, add_user, default=False)
    state = client.app.state
    at = datetime.now(UTC) - timedelta(hours=1)

    async def seed() -> tuple[str, str]:
        async with state.database.session() as session:
            ada = await session.scalar(select(User).where(User.username == "grace"))
            graph = await session.scalar(select(Graph).where(Graph.name == "airways"))
            decided, pending = (
                Session(user_id=ada.id, graph_id=graph.id, llm=LLM, title="decided"),
                Session(user_id=ada.id, graph_id=graph.id, llm=LLM, title="pending"),
            )
            session.add_all([decided, pending])
            await session.flush()
            turns = [
                Turn(session_id=decided.id, n=1, question="a", state=TurnState.ANSWERED, took_ms=5000.0, created_at=at),
                Turn(
                    session_id=decided.id,
                    n=2,
                    question="b",
                    state=TurnState.ANSWERED,
                    took_ms=2000.0,
                    created_at=at + timedelta(seconds=45),
                ),
                Turn(
                    session_id=decided.id,
                    n=3,
                    question="c",
                    state=TurnState.ANSWERED,
                    took_ms=1000.0,
                    created_at=at + timedelta(seconds=60),
                ),
                Turn(session_id=pending.id, n=1, question="d", state=TurnState.ANSWERED, took_ms=1000.0, created_at=at),
            ]
            session.add_all(turns)
            await session.flush()
            for turn, state_, when in (
                (turns[0], StepState.ACCEPTED, at + timedelta(seconds=15)),
                (turns[3], StepState.OPEN, None),
            ):
                proposal = Proposal(session_id=turn.session_id, turn_id=turn.id, graph_id=graph.id, summary="s")
                session.add(proposal)
                await session.flush()
                session.add(
                    ProposalStep(
                        proposal_id=proposal.id, n=1, kind="property.add", target={}, state=state_, decided_at=when
                    )
                )
            return str(decided.id), str(pending.id)

    decided_id, pending_id = client.portal.call(seed)
    got = client.get(f"{SESSIONS}/{decided_id}", headers=analyst).json()
    still = client.get(f"{SESSIONS}/{pending_id}", headers=analyst).json()

    first, second, third = got["turns"]
    assert (first["approval_ms"], first["idle_ms"]) == (0, 0)
    assert (second["approval_ms"], second["idle_ms"]) == (10_000, 30_000)  # the step was decided 10 s after the answer
    assert (third["approval_ms"], third["idle_ms"]) == (0, 13_000)  # an answer with no steps has no approval
    assert got["approving_ms"] is None
    assert still["approving_ms"] and still["approving_ms"] > 0  # a step is still open


def test_a_bug_mid_turn_ends_the_stream_with_an_error_and_the_turn_is_failed_never_stopped(
    client: TestClient, add_user: Callable[..., Account], airports: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, _, analyst = _setup(client, add_user)
    session = _start(client, analyst).json()

    async def a_bug(*_: Any, **__: Any) -> None:
        raise RuntimeError("a bug")

    monkeypatch.setattr(runtime, "_llm_step", a_bug)
    events = _events(client, f"{SESSIONS}/{session['id']}/turns", analyst, "Name the models.")
    kept = client.get(f"{SESSIONS}/{session['id']}", headers=analyst).json()

    kind, error = events[-1]
    assert kind == "error" and error["code"] == "internal_error" and error["request_id"]
    assert error["detail"] == "An unexpected error occurred."  # the bug's own words never reach the person
    assert [t["state"] for t in kept["turns"]] == ["failed"]


def test_a_person_keeps_their_sessions_for_90_days_unless_they_say_otherwise(
    client: TestClient, add_user: Callable[..., Account], airports: None
) -> None:
    _, admin, analyst = _setup(client, add_user, default=False)
    url = "/api/assistant/preferences"

    first = client.get(url, headers=analyst).json()["keep_days"]
    thirty = client.put(url, json={"keep_days": 30}, headers=analyst).json()["keep_days"]
    forever = client.put(url, json={"keep_days": -1}, headers=analyst).json()["keep_days"]
    too_short = client.put(url, json={"keep_days": 3}, headers=analyst)
    unchanged = client.put(url, json={}, headers=analyst).json()["keep_days"]
    back = client.put(url, json={"keep_days": None}, headers=analyst).json()["keep_days"]
    theirs = client.get(url, headers=admin).json()["keep_days"]

    assert first == {"value": 90, "default": 90, "min": 7, "max": 3650, "overridden": False}
    assert (thirty["value"], thirty["overridden"]) == (30, True) and forever["value"] == -1
    assert too_short.status_code == 422
    assert unchanged["value"] == -1  # a key left out stays
    assert (back["value"], back["overridden"]) == (90, False)  # null goes back to the install default
    assert theirs["overridden"] is False  # another person's preference is their own


def test_a_person_sets_their_turn_limits_and_an_out_of_range_value_changes_nothing(
    client: TestClient, add_user: Callable[..., Account], airports: None
) -> None:
    _, _, analyst = _setup(client, add_user, default=False)
    url = "/api/assistant/preferences"

    first = client.get(url, headers=analyst).json()
    set_ = client.put(url, json={"max_tokens": 1_000, "max_steps": 3}, headers=analyst).json()
    refused = [
        client.put(url, json=body, headers=analyst).status_code for body in ({"max_tokens": 100}, {"max_steps": 41})
    ]
    kept = client.get(url, headers=analyst).json()
    back = client.put(url, json={"max_tokens": None, "max_steps": None}, headers=analyst).json()

    assert first["max_tokens"] == {"value": 4096, "default": 4096, "min": 256, "max": 32000, "overridden": False}
    assert first["max_steps"] == {"value": 12, "default": 12, "min": 1, "max": 40, "overridden": False}
    assert (set_["max_tokens"]["value"], set_["max_steps"]["value"]) == (1_000, 3)
    assert refused == [422, 422] and (kept["max_tokens"]["value"], kept["max_steps"]["value"]) == (1_000, 3)
    assert (back["max_tokens"]["overridden"], back["max_steps"]["value"]) == (False, 12)


def test_the_sweep_deletes_a_session_past_its_owners_keep_days_and_leaves_the_rest(
    client: TestClient, add_user: Callable[..., Account], airports: None
) -> None:
    _setup(client, add_user, default=False)
    add_user("bob")
    state = client.app.state
    now = datetime.now(UTC)

    async def seed_and_sweep() -> dict[str, bool]:
        async with state.database.session() as session:
            ada = await session.scalar(select(User).where(User.username == "grace"))
            grace = await session.scalar(select(User).where(User.username == "bob"))
            graph = await session.scalar(select(Graph).where(Graph.name == "airways"))
            made: dict[str, Session] = {}
            for title, owner, days, turn_state in (
                ("old", ada, 100, TurnState.ANSWERED),
                ("recent", ada, 10, TurnState.ANSWERED),
                ("running", ada, 100, TurnState.RUNNING),
                ("waiting", ada, 100, TurnState.ANSWERED),
                ("graces", grace, 100, TurnState.ANSWERED),
            ):
                row = Session(user_id=owner.id, graph_id=graph.id, llm=LLM, title=title)
                session.add(row)
                await session.flush()
                session.add(
                    Turn(
                        session_id=row.id, n=1, question=title, state=turn_state, created_at=now - timedelta(days=days)
                    )
                )
                made[title] = row
            await session.flush()
            proposal = Proposal(
                session_id=made["waiting"].id,
                turn_id=(await session.scalar(select(Turn.id).where(Turn.session_id == made["waiting"].id))),
                graph_id=graph.id,
                summary="s",
            )
            session.add(proposal)
            await session.flush()
            session.add(ProposalStep(proposal_id=proposal.id, n=1, kind="property.add", target={}))
            session.add(AssistantPreferences(user_id=grace.id, keep_days=365))  # grace keeps theirs longer
        async with state.database.session() as session:
            gone = await delete_expired(session, state.settings)
        async with state.database.session() as session:
            left = set(await session.scalars(select(Session.title)))
        return {"gone": gone, **{t: t in left for t in ("old", "recent", "running", "waiting", "graces")}}

    result = client.portal.call(seed_and_sweep)

    assert result == {"gone": 1, "old": False, "recent": True, "running": True, "waiting": True, "graces": True}


def test_a_turn_an_engine_left_running_is_failed_after_a_while_and_a_recent_one_is_left(
    client: TestClient, add_user: Callable[..., Account], airports: None
) -> None:
    _setup(client, add_user, default=False)
    state = client.app.state
    now = datetime.now(UTC)

    async def seed_and_sweep() -> tuple[int, dict[str, str]]:
        async with state.database.session() as session:
            ada = await session.scalar(select(User).where(User.username == "grace"))
            graph = await session.scalar(select(Graph).where(Graph.name == "airways"))
            for title, age in (("stuck", timedelta(hours=2)), ("fresh", timedelta(minutes=1))):
                row = Session(user_id=ada.id, graph_id=graph.id, llm=LLM, title=title)
                session.add(row)
                await session.flush()
                session.add(Turn(session_id=row.id, n=1, question=title, state=TurnState.RUNNING, created_at=now - age))
        async with state.database.session() as session:
            failed = await fail_stale_turns(session)
        async with state.database.session() as session:
            rows = (
                await session.execute(select(Session.title, Turn.state).join(Turn, Turn.session_id == Session.id))
            ).all()
        return failed, {title: turn_state.value for title, turn_state in rows}

    failed, states = client.portal.call(seed_and_sweep)

    assert failed >= 1 and states["stuck"] == "failed" and states["fresh"] == "running"


def test_a_person_who_keeps_them_for_ever_loses_nothing_to_the_sweep(
    client: TestClient, add_user: Callable[..., Account], airports: None
) -> None:
    _setup(client, add_user, default=False)
    state = client.app.state

    async def seed_and_sweep() -> int:
        async with state.database.session() as session:
            ada = await session.scalar(select(User).where(User.username == "grace"))
            graph = await session.scalar(select(Graph).where(Graph.name == "airways"))
            row = Session(user_id=ada.id, graph_id=graph.id, llm=LLM, title="ancient")
            session.add_all([row, AssistantPreferences(user_id=ada.id, keep_days=-1)])
            await session.flush()
            session.add(Turn(session_id=row.id, n=1, question="q", created_at=datetime.now(UTC) - timedelta(days=4000)))
        async with state.database.session() as session:
            return await delete_expired(session, state.settings)

    assert client.portal.call(seed_and_sweep) == 0


def test_a_session_runs_on_its_agents_llm_and_starts_none_once_that_llm_is_off(
    client: TestClient, add_user: Callable[..., Account], airports: None
) -> None:
    _, admin, analyst = _setup(client, add_user)
    llm_id = next(c["id"] for c in client.get("/api/connections", headers=admin).json() if c["kind"] == "ollama")
    agent = client.post("/api/agents", json={"name": "finder", "connection_id": llm_id, "llm": LLM}, headers=analyst)

    started = _start(client, analyst, agent.json()["id"])
    client.patch(f"/api/connections/{llm_id}/llms", json={"llms": {LLM: {"in_use": False}}}, headers=admin)
    refused = _start(client, analyst, agent.json()["id"])

    assert started.status_code == 201
    assert (started.json()["agent_id"], started.json()["llm"]) == (agent.json()["id"], LLM)
    assert (refused.status_code, refused.json()["code"]) == (422, "assistant.no_llm")


def test_another_persons_agent_starts_no_session(
    client: TestClient, add_user: Callable[..., Account], airports: None
) -> None:
    _, grace, _ = _setup(client, add_user)
    bobs = client.post("/api/agents", json={"name": "bobs"}, headers=_bearer(client, add_user("bob"))).json()

    started = _start(client, grace, bobs["id"])
    no_agent = client.post(SESSIONS, json={"graph": "airways"}, headers=grace)

    assert (started.status_code, started.json()["code"]) == (404, "not_found")
    assert no_agent.status_code == 422


async def _running_turn(client: TestClient, session_id: str, username: str) -> int:
    """Save a turn as running, as a question does before its loop, without calling the LLM."""
    state = client.app.state
    async with state.database.session() as session:
        user = await session.scalar(select(User).where(User.username == username))
        graph = await session.scalar(select(Graph).where(Graph.name == "airways"))
    principal = Principal(user.id, user.username, "access_token")
    ctx = Context(state.database, state.connector_pool, state.settings, principal, None, graph)
    return (await begin(ctx, uuid.UUID(session_id), "Which airports?", [], None)).n


def test_no_llm_another_persons_session_and_a_running_turn_are_refused(
    client: TestClient, add_user: Callable[..., Account], airports: None
) -> None:
    _, admin, analyst = _setup(client, add_user, default=False)
    at = SESSIONS
    llm_id = next(c["id"] for c in client.get("/api/connections", headers=admin).json() if c["kind"] == "ollama")

    no_default = _start(client, analyst)
    agent = client.post("/api/agents", json={"name": "finder", "connection_id": llm_id, "llm": LLM}, headers=analyst)
    mine = _start(client, analyst, agent.json()["id"]).json()
    by_other = client.get(f"{at}/{mine['id']}", headers=_bearer(client, add_user("bob")))
    turns = f"{at}/{mine['id']}/turns"
    client.portal.call(_running_turn, client, mine["id"], "grace")
    busy = client.post(turns, json={"question": "And again?"}, headers=analyst)
    stopped = client.post(f"/api/agents/runs/{mine['id']}/stop", headers=analyst)
    again = client.post(f"/api/agents/runs/{mine['id']}/stop", headers=analyst)
    after = client.get(f"{at}/{mine['id']}", headers=analyst).json()

    assert (no_default.status_code, no_default.json()["code"]) == (422, "assistant.no_llm")
    assert by_other.status_code == 404  # another person's session is not found
    assert (busy.status_code, busy.json()["code"]) == (409, "assistant.busy")
    assert stopped.status_code == 204
    assert (again.status_code, again.json()["code"]) == (409, "agent.not_running")
    assert [(t["n"], t["state"]) for t in after["turns"]] == [(1, "stopped")]


def test_the_panel_reads_what_would_refuse_a_question_before_it_is_asked(
    client: TestClient, add_user: Callable[..., Account], airports: None
) -> None:
    _, admin, analyst = _setup(client, add_user)
    ready = f"{SESSIONS.removesuffix('/sessions')}/ready"
    explore = _builtin(client, analyst)
    llm_id = next(c["id"] for c in client.get("/api/connections", headers=admin).json() if c["kind"] == "ollama")
    bare = client.post("/api/agents", json={"name": "finder", "connection_id": llm_id, "llm": LLM}, headers=analyst)
    uncapped = client.post(
        "/api/connections", json={"name": "ollama-2", "kind": "ollama", "config": {"url": OLLAMA}}, headers=admin
    ).json()
    client.patch(f"/api/connections/{uncapped['id']}/llms", json={"llms": {LLM: {"in_use": True}}}, headers=admin)
    other = client.post(
        "/api/agents", json={"name": "other", "connection_id": uncapped["id"], "llm": LLM}, headers=analyst
    )

    fine = client.get(ready, params={"agent": explore}, headers=analyst).json()
    no_job = client.get(ready, params={"agent": bare.json()["id"]}, headers=analyst).json()
    no_cap = client.get(ready, params={"agent": other.json()["id"]}, headers=analyst).json()
    client.put("/api/llm-defaults", json={"assistant": None}, headers=admin)
    client.patch(f"/api/connections/{llm_id}/llms", json={"llms": {LLM: {"in_use": False}}}, headers=admin)
    no_llm = client.get(ready, params={"agent": explore}, headers=analyst).json()
    someone_elses = client.get(ready, params={"agent": explore}, headers=_bearer(client, add_user("bob")))

    assert fine == {"problems": []}
    assert [p["code"] for p in no_job["problems"]] == ["access.no_job"]
    assert [p["code"] for p in no_cap["problems"]] == ["access.no_job", "access.no_cap"]
    assert no_llm["problems"][0]["code"] == "assistant.no_llm"
    assert someone_elses.status_code == 404


async def _propose(client: TestClient, username: str, session_id: str, steps: list[dict]) -> tuple[dict, list[dict]]:
    """Run the propose tool as ``username`` inside a turn of their session, as the runtime would, without the LLM:
    in the session's Graph, or on none, as its agent."""
    state = client.app.state
    async with state.database.session() as session:
        user = await session.scalar(select(User).where(User.username == username))
        row = await session.get(Session, uuid.UUID(session_id))
        graph = await session.get(Graph, row.graph_id) if row.graph_id else None
    principal = Principal(user.id, user.username, "access_token")
    ctx = Context(state.database, state.connector_pool, state.settings, principal, None, graph)
    begun = await begin(ctx, row.id, "Change it", [], None)
    run = ToolRun(
        state.database,
        state.connector_pool,
        principal,
        state.settings,
        None,
        graph.id if graph else None,
        skills=begun.skills,
        agent_id=row.agent_id,
    )
    run.session_id, run.turn_id = begun.session_id, begun.turn_id
    result = await call(run, "propose", {"summary": "Change the model", "steps": steps})
    return json.loads(result.text), result.blocks


IATA = {"kind": "property.add", "model": "Air", "type": "airport", "args": {"name": "iata", "index": "range"}}


def _types(client: TestClient, graph: str, headers: dict, number: int) -> dict[str, list[str]]:
    version = client.get(f"{graph}/models/Air/versions/{number}", headers=headers).json()
    return {t["name"]: [p["name"] for p in t["properties"]] for t in version["node_types"]}


def _decided(client: TestClient, admin: dict) -> list[tuple]:
    """The access record's decided steps, oldest first: action, status, who, step, and what it made or why stale."""
    params = {"action": ["proposal_accepted", "proposal_rejected"]}
    events = client.get("/api/access/audit", params=params, headers=admin).json()["events"]
    return [
        (
            e["action"],
            e["status"],
            e["username"],
            e["detail"]["n"],
            e["detail"].get("result") or e["detail"].get("stale"),
        )
        for e in reversed(events)
    ]


def test_accepted_steps_land_in_the_draft_in_order_and_nothing_reaches_the_database_until_publish(
    client: TestClient, add_user: Callable[..., Account], airports: None
) -> None:
    graph, admin, _ = _setup(client, add_user)
    modeller = admin
    session = _start(client, modeller).json()
    country = {
        "kind": "node_type.add",
        "model": "Air",
        "args": {"name": "country", "properties": [{"name": "code", "key": True}]},
    }

    told, blocks = client.portal.call(_propose, client, "grace", session["id"], [IATA, country])
    accepted = client.post(f"/api/assistant/proposals/{told['proposal']}/accept", headers=modeller)
    with GraphDatabase.driver(NEO4J["uri"], auth=("neo4j", NEO4J["password"])) as driver:
        indexed = driver.execute_query("SHOW INDEXES YIELD properties WHERE 'iata' IN properties").records

    assert [(s["n"], s["kind"], s["issues"]) for s in told["steps"]] == [
        (1, "property.add", []),
        (2, "node_type.add", []),
    ]
    assert blocks[0]["kind"] == "proposal" and blocks[0]["id"] == told["proposal"]
    assert accepted.status_code == 200, accepted.text
    assert [(s["state"], s["result"]["draft"]) for s in accepted.json()["steps"]] == [("accepted", 2)] * 2
    assert _types(client, graph, modeller, 2) == {"airport": ["code", "name", "iata"], "country": ["code"]}
    assert _types(client, graph, modeller, 1) == {"airport": ["code", "name"]}
    assert indexed == []
    assert [d[:4] for d in _decided(client, admin)] == [("proposal_accepted", 200, "grace", n) for n in (1, 2)]
    edits = client.get(f"{graph}/models/Air/versions/2/changes", headers=modeller).json()
    assert [(c["target"], c["actor"], c["proposal_id"]) for c in edits] == [
        ("airport.iata", "grace", told["proposal"]),
        ("country", "grace", told["proposal"]),
    ]


KEY = [{"name": "code", "key": True}]


def test_a_step_that_reads_a_type_a_later_step_makes_moves_after_it(
    client: TestClient, add_user: Callable[..., Account], airports: None
) -> None:
    _, admin, _ = _setup(client, add_user)
    modeller = admin
    session = _start(client, modeller).json()
    written = [
        {
            "kind": "edge_type.add",
            "model": "Air",
            "args": {"name": "in_country", "source": "airport", "target": "country"},
        },
        {"kind": "node_type.add", "model": "Air", "args": {"name": "country", "properties": KEY}},
        {"kind": "node_type.add", "model": "Air", "args": {"name": "city", "properties": KEY}},
        {"kind": "node_type.change", "model": "Air", "type": "city", "args": {"name": "town"}},
        {"kind": "property.add", "model": "Air", "type": "town", "args": {"name": "population"}},
        {"kind": "property.add", "model": "Air", "type": "nowhere", "args": {"name": "x"}},
    ]

    told, _ = client.portal.call(_propose, client, "grace", session["id"], written)

    assert [(s["kind"], s["target"]["type"], s["issues"]) for s in told["steps"]] == [
        ("node_type.add", "country", []),
        ("edge_type.add", "in_country", []),
        ("node_type.add", "city", []),
        ("node_type.change", "city", []),
        ("property.add", "town", []),
        ("property.add", "nowhere", ["Air has no type named nowhere."]),
    ]


def test_a_step_whose_draft_was_discarded_is_stale_and_changes_nothing(
    client: TestClient, add_user: Callable[..., Account], airports: None
) -> None:
    graph, admin, _ = _setup(client, add_user)
    session = _start(client, admin).json()
    client.post(f"{graph}/models/Air/draft", headers=admin)

    told, _ = client.portal.call(_propose, client, "grace", session["id"], [IATA])
    client.delete(f"{graph}/models/Air/draft", headers=admin)
    client.post(f"{graph}/models/Air/draft", headers=admin)  # v2 again, but another draft
    accepted = client.post(f"/api/assistant/proposals/{told['proposal']}/steps/1/accept", headers=admin)
    step = client.get(f"/api/assistant/proposals/{told['proposal']}", headers=admin).json()["steps"][0]

    assert (accepted.status_code, accepted.json()["code"]) == (409, "proposal.stale")
    assert step["state"] == "stale" and "published or discarded" in step["reason"]
    assert _types(client, graph, admin, 2) == {"airport": ["code", "name"]}
    [(action, status, _, n, why)] = _decided(client, admin)
    assert (action, status, n) == ("proposal_accepted", 409, 1) and "published or discarded" in why


def test_a_proposal_is_its_persons_alone_and_another_person_cannot_decide_it(
    client: TestClient, add_user: Callable[..., Account], airports: None
) -> None:
    graph, admin, _ = _setup(client, add_user)
    other = _bearer(client, add_user("bob"))
    session = _start(client, admin).json()

    told, _ = client.portal.call(_propose, client, "grace", session["id"], [IATA])
    at = f"/api/assistant/proposals/{told['proposal']}"
    by_other = client.post(f"{at}/steps/1/accept", headers=other)
    rejected = client.post(f"{at}/steps/1/reject", headers=admin)
    versions = client.get(f"{graph}/models/Air/versions", headers=admin).json()

    assert by_other.status_code == 404  # not their proposal
    assert rejected.json()["steps"][0]["state"] == "rejected"
    assert [v["number"] for v in versions] == [1]
    assert _decided(client, admin) == [("proposal_rejected", 200, "grace", 1, None)]


READERS = {"name": "Readers", "models": [{"graph": "airways", "model": "Air", "default_level": "readable"}]}


def _on_none(client: TestClient, headers: dict, key: str) -> str:
    """A session of the built-in ``key`` on no Graph."""
    return _start(client, headers, _builtin(client, headers, key), graph=None).json()["id"]


def test_a_policy_and_an_agent_proposed_on_no_graph_are_accepted_as_the_person(
    client: TestClient, add_user: Callable[..., Account], airports: None
) -> None:
    _, admin, grace = _setup(client, add_user)
    decide = "/api/assistant/proposals/{}/accept"

    def proposed(key: str, step: dict) -> dict:
        return client.portal.call(_propose, client, "grace", _on_none(client, grace, key), [step])[0]

    made = proposed("agents", {"kind": "agent.create", "args": {"name": "Finder"}})
    agent = client.post(decide.format(made["proposal"]), headers=grace)
    policy = proposed("access", {"kind": "policy.create", "args": READERS})
    created = client.post(decide.format(policy["proposal"]), headers=grace)
    job = proposed("access", {"kind": "policy.attach", "policy": "Readers", "agent": "Finder"})
    attached = client.post(decide.format(job["proposal"]), headers=grace)
    finder = next(a for a in client.get("/api/agents", headers=grace).json() if a["name"] == "Finder")

    assert [r.status_code for r in (agent, created, attached)] == [200, 200, 200], attached.text
    assert [s["kind"] for p in (made, policy, job) for s in p["steps"]] == [
        "agent.create",
        "policy.create",
        "policy.attach",
    ]
    assert (finder["skills"], finder["job"]["name"]) == (["graph.read", "files"], "Readers")
    assert [d[:4] for d in _decided(client, admin)] == [("proposal_accepted", 200, "grace", 1)] * 3


def test_an_agent_never_proposes_on_itself_or_its_job_nor_a_kind_outside_its_skills(
    client: TestClient, add_user: Callable[..., Account], airports: None
) -> None:
    _, _, grace = _setup(client, add_user)
    mine = client.post("/api/policies", json={"name": "Mine"}, headers=grace).json()
    client.post(
        f"/api/policies/{mine['id']}/attachments", json={"agent_id": _builtin(client, grace, "access")}, headers=grace
    )

    def refused(step: dict) -> InvanaError:
        with pytest.raises(InvanaError) as error:
            client.portal.call(_propose, client, "grace", _on_none(client, grace, "access"), [step])
        return error.value

    own_job = refused({"kind": "policy.change", "policy": "Mine", "args": {"note": "More"}})
    attach_to_itself = refused({"kind": "policy.attach", "policy": "Metadata only", "agent": "Access"})
    not_its_skill = refused({"kind": "agent.create", "args": {"name": "Helper"}})

    assert (own_job.code, attach_to_itself.code) == ("access.self", "access.self")
    assert (
        not_its_skill.code == "validation_failed"
        and "agent.create is not a kind you may propose" in not_its_skill.detail
    )
    assert client.get("/api/policies", headers=grace).json()[1]["note"] == ""  # nothing proposed, nothing changed


def test_a_policy_step_is_stale_once_the_policy_moved_and_changes_nothing(
    client: TestClient, add_user: Callable[..., Account], airports: None
) -> None:
    _, _, grace = _setup(client, add_user)
    readers = client.post("/api/policies", json=READERS, headers=grace).json()
    access = _on_none(client, grace, "access")

    told, _ = client.portal.call(
        _propose, client, "grace", access, [{"kind": "policy.change", "policy": "Readers", "args": {"note": "Finders"}}]
    )
    client.put(f"/api/policies/{readers['id']}", json=READERS | {"note": "By hand"}, headers=grace)
    accepted = client.post(f"/api/assistant/proposals/{told['proposal']}/steps/1/accept", headers=grace)
    step = client.get(f"/api/assistant/proposals/{told['proposal']}", headers=grace).json()["steps"][0]

    assert (accepted.status_code, accepted.json()["code"]) == (409, "proposal.stale")
    assert step["state"] == "stale" and "Readers changed since this was proposed" in step["reason"]
    assert client.get(f"/api/policies/{readers['id']}", headers=grace).json()["note"] == "By hand"


def test_which_records_keep_what_a_run_counts_and_the_count_and_preview_show_it(
    client: TestClient, add_user: Callable[..., Account], graphdb: tuple[str, dict]
) -> None:
    _, admin, _ = _setup(client, add_user, graphdb=graphdb)
    dublin = [{"property": "code", "op": "eq", "value": "DUB"}]
    tabs = {
        "name": "Dublin only",
        "models": [{"graph": "airways", "model": "Air", "default_level": "readable"}],
        "fields": [{"graph": "airways", "target": "Air.airport.name", "level": "masked"}],
        "records": [{"graph": "airways", "type": "Air.airport", "where": dublin}],
    }
    count = client.post(
        "/api/policies/records/count", json={"graph": "airways", "type": "Air.airport", "where": dublin}, headers=admin
    ).json()
    shown = client.post(
        "/api/policies/preview", json={"tabs": tabs, "graph": "airways", "type": "Air.airport"}, headers=admin
    ).json()
    job = client.post("/api/policies", json=tabs, headers=admin).json()["id"]
    state = client.app.state  # type: ignore[attr-defined]
    gates: list[Gateway] = []  # one conversation's gateway, so a stand-in holds from one call to the next

    async def as_job(name: str, args: dict) -> str:
        async with state.database.session() as session:
            user = await session.scalar(select(User).where(User.username == "grace"))
            g = await session.scalar(select(Graph).where(Graph.name == "airways"))
            policy = await load_policy(session, uuid.UUID(job))
            models = await actives(session, g)
            view = graph_view(policy, g.id, models)
        if not gates:
            key = state.settings.encryption_key
            gates.append(Gateway(state.database, SecretBox(key), key, user_id=user.id, agent_id=None, graph=g))
            await gates[0].begin()
        reach = Reach(job=policy, cap=policy, job_view=view, cap_view=view)
        principal = Principal(user.id, user.username, "access_token")
        run = ToolRun(
            state.database,
            state.connector_pool,
            principal,
            state.settings,
            None,
            g.id,
            reach=reach,
            gate=gates[0],
            skills=frozenset(SKILLS),
        )
        return (await call(run, name, args)).text

    found = json.loads(client.portal.call(as_job, "find_records", {"model": "Air", "type": "airport"}))
    named = {"model": "Air", "type": "airport", "where": {"name": "AIRPORT_NAME_1"}}
    by_stand_in = json.loads(client.portal.call(as_job, "find_records", named))
    typed = json.loads(client.portal.call(as_job, "read_type", {"model": "Air", "type": "airport"}))

    assert count == {"matched": 1, "total": 2}
    assert shown["key"] == "DUB"
    assert {f["field"]: (f["level"], f["value"]) for f in shown["fields"]} == {
        "code": ("readable", "DUB"),
        "name": ("masked", "AIRPORT_NAME_1"),
    }
    assert found["total"] == 1
    assert found["rows"] == [{"code": "DUB", "name": "AIRPORT_NAME_1"}]  # Readable is the value, Masked a stand-in
    assert (by_stand_in["total"], by_stand_in["rows"]) == (1, found["rows"])  # the stand-in filters as its value
    assert typed["records"] == 1


def test_an_access_session_has_no_graph_and_find_records_there_takes_one(
    client: TestClient, add_user: Callable[..., Account], airports: None
) -> None:
    _, _, grace = _setup(client, add_user)
    state = client.app.state
    access = _start(client, grace, _builtin(client, grace, "access"), graph=None)
    explore_on_none = _start(client, grace, graph=None)

    async def as_access() -> tuple[dict, str]:
        async with state.database.session() as session:
            user = await session.scalar(select(User).where(User.username == "grace"))
        principal = Principal(user.id, user.username, "access_token")
        skills = frozenset(s.name for s in BUILTINS["access"].skills)
        run = ToolRun(state.database, state.connector_pool, principal, state.settings, None, skills=skills)
        found = await call(run, "find_records", {"graph": "airways", "model": "Air", "type": "airport", "q": "Dub"})
        unnamed = ToolRun(state.database, state.connector_pool, principal, state.settings, None, skills=skills)
        with pytest.raises(ValidationFailed) as refused:
            await call(unnamed, "find_records", {"model": "Air", "type": "airport"})
        return json.loads(found.text), refused.value.detail

    found, unnamed = client.portal.call(as_access)
    by_access = client.get(SESSIONS, params={"agent": access.json()["agent_id"]}, headers=grace).json()

    assert access.status_code == 201 and access.json()["graph"] is None
    assert (explore_on_none.status_code, explore_on_none.json()["code"]) == (422, "validation_failed")
    assert found["total"] == 1
    assert "list_graphs" in unnamed
    assert [r["id"] for r in by_access["sessions"]] == [access.json()["id"]]


def test_agents_history_lists_conversations_with_the_persons_own_agents_and_never_another_built_ins(
    client: TestClient, add_user: Callable[..., Account], airports: None
) -> None:
    _, _, grace = _setup(client, add_user)
    finder = client.post("/api/agents", json={"name": "finder"}, headers=grace).json()["id"]
    agents = _builtin(client, grace, "agents")
    on_agents = _on_none(client, grace, "agents")
    own_on_none = _start(client, grace, finder, graph=None).json()["id"]
    own_in_graph = _start(client, grace, finder).json()["id"]
    explore = _start(client, grace).json()["id"]

    history = client.get(SESSIONS, params={"agent": agents, "own_agents": True}, headers=grace).json()
    built_in_only = client.get(SESSIONS, params={"agent": agents}, headers=grace).json()

    assert {s["id"] for s in history["sessions"]} == {on_agents, own_on_none, own_in_graph}
    assert explore not in {s["id"] for s in history["sessions"]}
    assert [s["id"] for s in built_in_only["sessions"]] == [on_agents]
