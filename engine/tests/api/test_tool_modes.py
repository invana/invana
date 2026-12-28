"""Tool modes: an allowed call is a step of its run; a job's ``deny`` is a refused step the turn answers past; ``ask``
waits for the person, who approves once, for the conversation, or denies; a request past its hours expires with its
turn, and stopping a waiting run denies it; an outside caller cannot be asked.

Runs against the test Postgres and a local stand-in for Ollama's chat API that, asked a question, calls
``list_policies`` (``find_records``, when offered) and, given the tool's answer, answers with its start: the turn's
path is what is under test, so the LLM must call the tool every time. Only the stand-in test reads a graph database,
the test Neo4j's two airports; the rest read policies.
"""

import asyncio
import json
import threading
import uuid
from collections.abc import Callable, Iterator
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any

import pytest
from fastapi.testclient import TestClient
from neo4j import GraphDatabase
from sqlalchemy import select, update

from invana.backend.access.identity.models import Principal, User
from invana.backend.ai.sessions import Turn, TurnState
from invana.backend.ai.tools.registry import ToolRun, call
from invana.backend.ai.tools.requests import ToolRequest, expire
from invana.backend.core.config import Settings
from invana.backend.core.db import Database, utcnow
from invana.backend.core.secrets import SecretBox
from invana.backend.policies.errors import ToolAsk
from invana.backend.policies.gateway import Gateway
from invana.backend.policies.models import RunStep
from tests.api.test_assistant import NEO4J, airports  # noqa: F401 - the fixture
from tests.api.test_connections import _bearer
from tests.conftest import Account

LLM = "stub"
TOOL = "list_policies"


@pytest.fixture
def ollama(monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    """A stand-in for Ollama's API: one LLM that takes tools, calls ``list_policies`` when asked, and answers with the
    start of what the tool said."""
    monkeypatch.setenv("INVANA_EGRESS_ALLOW", "127.0.0.1")

    class Stub(BaseHTTPRequestHandler):
        def _answer(self, body: dict[str, Any]) -> None:
            data = json.dumps(body).encode()
            self.send_response(200)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:
            answers = {"/api/version": {"version": "0.0.0"}, "/api/tags": {"models": [{"name": LLM}]}}
            self._answer(answers.get(self.path, {"models": []}))

        def do_POST(self) -> None:
            sent = json.loads(self.rfile.read(int(self.headers.get("content-length", 0))) or b"{}")
            if self.path == "/api/show":
                self._answer({"capabilities": ["completion", "tools"]})
                return
            last = sent["messages"][-1]
            message: dict[str, Any] = {"role": "assistant", "content": f"Answered: {last['content'][:40]}"}
            if last["role"] == "user" and sent.get("tools"):
                called: dict[str, Any] = {"name": TOOL}
                if any(t["function"]["name"] == "find_records" for t in sent["tools"]):
                    called = {"name": "find_records", "arguments": {"model": "Air", "type": "airport"}}
                message = {"role": "assistant", "content": "", "tool_calls": [{"function": called}]}
            self._answer({"message": message, "done_reason": "stop", "prompt_eval_count": 5, "eval_count": 3})

        def log_message(self, *_: object) -> None:
            pass

    server = HTTPServer(("127.0.0.1", 0), Stub)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


def _setup(client: TestClient, owner: dict[str, str], ollama: str, mode: str) -> str:
    """An agent with ``access.read`` on the stand-in LLM, whose job names ``list_policies`` at ``mode``; its id."""
    llm = client.post(
        "/api/connections", json={"name": "ollama", "kind": "ollama", "config": {"url": ollama}}, headers=owner
    ).json()["id"]
    client.patch(f"/api/connections/{llm}/llms", json={"llms": {LLM: {"in_use": True}}}, headers=owner)
    starter = client.get("/api/policies", headers=owner).json()[0]["id"]
    client.post(f"/api/policies/{starter}/attachments", json={"connection_id": llm}, headers=owner)
    body = {"name": "Reader", "skills": ["access.read"], "connection_id": llm, "llm": LLM}
    agent = client.post("/api/agents", json=body, headers=owner).json()["id"]
    tools = [{"connection_id": None, "tool": TOOL, "mode": mode}]
    job = client.post("/api/policies", json={"name": "Reader job", "tools": tools}, headers=owner).json()["id"]
    client.post(f"/api/policies/{job}/attachments", json={"agent_id": agent}, headers=owner)
    return agent


def _session(client: TestClient, owner: dict[str, str], agent: str) -> str:
    return client.post("/api/assistant/sessions", json={"agent_id": agent}, headers=owner).json()["id"]


def _stream(client: TestClient, url: str, owner: dict[str, str], body: dict[str, Any]) -> dict[str, list[dict]]:
    """The events a streamed route answers, by kind."""
    found: dict[str, list[dict]] = {}
    with client.stream("POST", url, json=body, headers=owner) as response:
        assert response.status_code == 200, response.read()
        kind = ""
        for line in response.iter_lines():
            if line.startswith("event: "):
                kind = line.removeprefix("event: ")
            elif line.startswith("data: "):
                found.setdefault(kind, []).append(json.loads(line.removeprefix("data: ")))
    return found


def _ask(client: TestClient, owner: dict[str, str], session: str) -> dict[str, list[dict]]:
    return _stream(client, f"/api/assistant/sessions/{session}/turns", owner, {"question": "Which policies?"})


def _steps(settings: Settings) -> list[tuple[str, str | None]]:
    """Every tool step, oldest first: its state and refusal."""

    async def read() -> list[tuple[str, str | None]]:
        database = Database(settings)
        try:
            async with database.session() as session:
                rows = await session.execute(
                    select(RunStep.state, RunStep.refusal).where(RunStep.kind == "tool").order_by(RunStep.created_at)
                )
                return [(s.value, r) for s, r in rows]
        finally:
            await database.dispose()

    return asyncio.run(read())


def test_deny_in_the_job_is_a_refused_step_and_the_turn_answers(
    ollama: str, client: TestClient, settings: Settings, add_user: Callable[..., Account]
) -> None:
    owner = _bearer(client, add_user("grace"))
    session = _session(client, owner, _setup(client, owner, ollama, "deny"))

    events = _ask(client, owner, session)

    assert [s["outcome"] for s in events["step"]] == ["access.tool_denied"]
    assert events["done"][0]["state"] == "answered"
    assert events["block"][0]["text"].startswith("Answered: access.tool_denied")
    assert _steps(settings) == [("refused", "access.tool_denied")]


def test_ask_waits_then_approve_once_runs_the_call_and_deny_tells_the_llm(
    ollama: str, client: TestClient, settings: Settings, add_user: Callable[..., Account]
) -> None:
    owner = _bearer(client, add_user("grace"))
    session = _session(client, owner, _setup(client, owner, ollama, "ask"))

    waited = _ask(client, owner, session)
    request = waited["request"][0]
    busy = client.post(f"/api/assistant/sessions/{session}/turns", json={"question": "Again?"}, headers=owner)
    pending = client.get("/api/assistant/requests", params={"state": "pending"}, headers=owner).json()
    waiting = client.get("/api/agents/runs", params={"status": "waiting"}, headers=owner).json()
    step = client.get(f"/api/agents/runs/{session}", headers=owner).json()["run_steps"][-1]
    approved = _stream(client, f"/api/assistant/requests/{request['id']}/approve", owner, {"scope": "once"})
    twice = client.post(f"/api/assistant/requests/{request['id']}/approve", json={"scope": "once"}, headers=owner)
    asked_again = _ask(client, owner, session)
    denied = _stream(client, f"/api/assistant/requests/{asked_again['request'][0]['id']}/deny", owner, {})
    turns = client.get(f"/api/assistant/sessions/{session}", headers=owner).json()["turns"]

    assert (request["tool"], request["connection"], request["arguments"]) == (TOOL, None, {})
    assert waited["done"][0]["state"] == "waiting" and "step" not in waited
    assert (busy.status_code, busy.json()["code"]) == (409, "assistant.busy")
    assert (request["verb"], request["destructive"], request["policy"]) == ("read", False, "Reader job")
    assert [(r["id"], r["verb"], r["destructive"], r["turn_n"], r["step_id"]) for r in pending] == [
        (request["id"], "read", False, 1, step["id"])
    ]
    assert ([r["id"] for r in waiting["runs"]], waiting["totals"]["waiting"]) == ([session], 1)
    assert [s["outcome"] for s in approved["step"]] == ["ok"]
    assert approved["done"][0]["state"] == "answered" and approved["block"][0]["text"].startswith("Answered: {")
    assert (twice.status_code, twice.json()["code"]) == (409, "request.decided")
    assert [s["outcome"] for s in denied["step"]] == ["access.request_denied"]
    assert denied["done"][0]["state"] == "answered"
    assert [(t["n"], t["state"]) for t in turns] == [(1, "answered"), (2, "answered")]
    assert _steps(settings) == [("sent", None), ("refused", "access.request_denied")]


def test_an_llm_step_shows_the_tools_sent_with_it(
    ollama: str, client: TestClient, add_user: Callable[..., Account]
) -> None:
    owner = _bearer(client, add_user("grace"))
    session = _session(client, owner, _setup(client, owner, ollama, "allow"))

    _ask(client, owner, session)
    steps = client.get("/api/activity/events", params={"kind": "llm"}, headers=owner).json()["events"]
    sent = [client.get(f"/api/activity/events/{s['id']}", headers=owner).json()["sent"] for s in steps]

    assert len(sent) == 2  # the round that called the tool, and the one that answered
    for text in sent:
        assert "Which policies?" in text
        assert "each with what it is attached to and its Graphs" in text  # list_policies, as it was described
        assert "read_policy" in text and "which records, the file paths and tools" in text  # offered, never called


def test_a_call_the_person_denied_shows_nothing_as_sent(
    ollama: str, client: TestClient, add_user: Callable[..., Account]
) -> None:
    owner = _bearer(client, add_user("grace"))
    session = _session(client, owner, _setup(client, owner, ollama, "ask"))
    request = _ask(client, owner, session)["request"][0]

    _stream(client, f"/api/assistant/requests/{request['id']}/deny", owner, {})
    step = client.get("/api/activity/events", params={"kind": "tool"}, headers=owner).json()["events"][0]
    detail = client.get(f"/api/activity/events/{step['id']}", headers=owner).json()

    assert (detail["state"], detail["refusal"]) == ("refused", "access.request_denied")
    assert detail["sent"] is None


@pytest.mark.usefixtures("airports")
def test_an_approved_call_sends_a_masked_value_as_its_stand_in_even_inside_a_readable_one(
    ollama: str, client: TestClient, add_user: Callable[..., Account]
) -> None:
    owner = _bearer(client, add_user("grace"))
    with GraphDatabase.driver(NEO4J["uri"], auth=("neo4j", NEO4J["password"])) as driver:
        driver.execute_query("MATCH (a:airport) SET a.desc = a.name + ' Airport'")  # Readable, holds the Masked name
    db = client.post("/api/connections", json={"name": "db", "kind": "neo4j", "config": NEO4J}, headers=owner).json()
    client.post("/api/graphs", json={"name": "airways", "connection_id": db["id"]}, headers=owner)
    drafted = {"name": "Air", "labels": ["airport"]}
    client.post("/api/graphs/airways/models/draft-from-data", json=drafted, headers=owner)
    assert client.post("/api/graphs/airways/models/Air/publish", json={"note": "t"}, headers=owner).status_code == 200
    llm = client.post(
        "/api/connections", json={"name": "ollama", "kind": "ollama", "config": {"url": ollama}}, headers=owner
    ).json()["id"]
    client.patch(f"/api/connections/{llm}/llms", json={"llms": {LLM: {"in_use": True}}}, headers=owner)
    tabs = {
        "name": "Names masked",
        "models": [{"graph": "airways", "model": "Air", "default_level": "readable"}],
        "fields": [{"graph": "airways", "target": "Air.airport.name", "level": "masked"}],
        "tools": [{"connection_id": None, "tool": "find_records", "mode": "ask"}],
    }
    policy = client.post("/api/policies", json=tabs, headers=owner).json()["id"]
    body = {"name": "Reader", "skills": ["graph.read"], "connection_id": llm, "llm": LLM}
    agent = client.post("/api/agents", json=body, headers=owner).json()["id"]
    for attached in ({"connection_id": llm}, {"agent_id": agent}):  # the cap and the job
        client.post(f"/api/policies/{policy}/attachments", json=attached, headers=owner)
    session = client.post(
        "/api/assistant/sessions", json={"agent_id": agent, "graph": "airways"}, headers=owner
    ).json()["id"]

    request = _ask(client, owner, session)["request"][0]
    approved = _stream(client, f"/api/assistant/requests/{request['id']}/approve", owner, {"scope": "once"})
    saw = approved["step"][0]["llm_saw"]

    assert "error" not in approved, approved["error"]  # not refused access.leak
    assert approved["done"][0]["state"] == "answered"
    assert "AIRPORT_NAME_1 Airport" in saw and "Dublin" not in saw and "Shannon" not in saw


def test_an_allowed_call_is_a_sent_step_of_the_run(
    ollama: str, client: TestClient, settings: Settings, add_user: Callable[..., Account]
) -> None:
    owner = _bearer(client, add_user("grace"))
    session = _session(client, owner, _setup(client, owner, ollama, "allow"))

    events = _ask(client, owner, session)
    run = client.get(f"/api/agents/runs/{session}", headers=owner).json()

    assert [s["outcome"] for s in events["step"]] == ["ok"]
    assert _steps(settings) == [("sent", None)]
    assert [(s["kind"], s["name"], s["state"]) for s in run["run_steps"] if s["kind"] == "tool"] == [
        ("tool", TOOL, "sent")
    ]


def test_approve_for_this_conversation_runs_the_next_call_unasked_and_another_session_asks_again(
    ollama: str, client: TestClient, settings: Settings, add_user: Callable[..., Account]
) -> None:
    owner = _bearer(client, add_user("grace"))
    agent = _setup(client, owner, ollama, "ask")
    session = _session(client, owner, agent)

    request = _ask(client, owner, session)["request"][0]
    _stream(client, f"/api/assistant/requests/{request['id']}/approve", owner, {"scope": "session"})
    next_call = _ask(client, owner, session)
    another = _ask(client, owner, _session(client, owner, agent))

    assert [s["outcome"] for s in next_call["step"]] == ["ok"] and "request" not in next_call
    assert another["done"][0]["state"] == "waiting" and len(another["request"]) == 1
    assert _steps(settings) == [("sent", None), ("sent", None), ("open", None)]  # one step a call, never two


def test_stopping_a_waiting_run_denies_its_request_and_a_stopped_run_cannot_stop_again(
    ollama: str, client: TestClient, settings: Settings, add_user: Callable[..., Account]
) -> None:
    owner = _bearer(client, add_user("grace"))
    session = _session(client, owner, _setup(client, owner, ollama, "ask"))
    request = _ask(client, owner, session)["request"][0]

    stopped = client.post(f"/api/agents/runs/{session}/stop", headers=owner)
    again = client.post(f"/api/agents/runs/{session}/stop", headers=owner)
    late = client.post(f"/api/assistant/requests/{request['id']}/approve", json={"scope": "once"}, headers=owner)
    shown = client.get("/api/assistant/requests", headers=owner).json()
    turns = client.get(f"/api/assistant/sessions/{session}", headers=owner).json()["turns"]
    waiting = client.get("/api/agents/runs", params={"status": "waiting"}, headers=owner).json()

    assert stopped.status_code == 204
    assert (waiting["runs"], waiting["totals"]["waiting"]) == ([], 0)
    assert (again.status_code, again.json()["code"]) == (409, "agent.not_running")
    assert (late.status_code, late.json()["code"]) == (409, "request.decided")
    assert [r["state"] for r in shown] == ["denied"]
    assert [t["state"] for t in turns] == ["stopped"]
    assert _steps(settings) == [("refused", "access.request_denied")]


def test_a_request_past_its_hours_is_expired_by_the_sweep_and_its_turn_stopped(
    ollama: str, client: TestClient, settings: Settings, add_user: Callable[..., Account]
) -> None:
    owner = _bearer(client, add_user("grace"))
    session = _session(client, owner, _setup(client, owner, ollama, "ask"))
    request = _ask(client, owner, session)["request"][0]

    async def sweep() -> tuple[int, TurnState, bool]:
        database = Database(settings)
        try:
            async with database.session() as s:
                ago = utcnow() - timedelta(hours=1)
                await s.execute(update(ToolRequest).values(expires_at=ago))
            async with database.session() as s:
                expired = await expire(s)
            async with database.session() as s:
                turn = await s.scalar(select(Turn).where(Turn.session_id == uuid.UUID(session)))
                return expired, turn.state, turn.resume is None
        finally:
            await database.dispose()

    expired, state, cleared = asyncio.run(sweep())
    late = client.post(f"/api/assistant/requests/{request['id']}/approve", json={"scope": "once"}, headers=owner)
    shown = client.get("/api/assistant/requests", headers=owner).json()

    assert (expired, state, cleared) == (1, TurnState.STOPPED, True)
    assert _steps(settings) == [("refused", "access.request_expired")]
    assert (late.status_code, late.json()["code"]) == (409, "request.decided")
    assert [r["state"] for r in shown] == ["expired"]


def test_ask_from_an_outside_caller_is_refused(
    ollama: str, client: TestClient, settings: Settings, add_user: Callable[..., Account]
) -> None:
    owner = _bearer(client, add_user("grace"))
    agent = uuid.UUID(_setup(client, owner, ollama, "ask"))
    state = client.app.state  # type: ignore[attr-defined]

    async def outside() -> ToolAsk | None:
        async with state.database.session() as session:
            user = await session.scalar(select(User).where(User.username == "grace"))
        principal = Principal(user.id, user.username, "access_token")
        key = state.settings.encryption_key
        gate = Gateway(state.database, SecretBox(key), key, user_id=user.id, agent_id=agent, graph=None)
        await gate.begin()
        run = ToolRun(
            state.database,
            state.connector_pool,
            principal,
            state.settings,
            None,
            gate=gate,
            skills=frozenset({"access.read"}),
            agent_id=agent,
            caller="external",
        )
        try:
            await call(run, TOOL, {})
        except ToolAsk as error:
            return error
        return None

    refused = client.portal.call(outside)

    assert refused is not None and refused.code == "access.tool_ask"
    assert _steps(settings) == [("refused", "access.tool_ask")]
