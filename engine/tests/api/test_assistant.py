"""The assistant: its read tools as the person asking, a turn streamed against a real LLM, and its refusals.

Runs against ``neo4j-test`` (two airports in one published model) and ``ollama-test``
(``qwen2.5:0.5b``, which takes tools). A 0.5B LLM samples: now and then it answers
without calling a tool, so the streamed turn is asked a few times; the stream, the
saved turn and its tokens are what is under test.
"""

import json
import os
import uuid
from collections.abc import Callable, Iterator

import pytest
from fastapi.testclient import TestClient
from neo4j import GraphDatabase
from sqlalchemy import select

from invana.backend.access.identity.models import Principal, User
from invana.backend.access.roles import Role
from invana.backend.ai.runtime import Context, begin
from invana.backend.ai.tools import ToolRun, run_tool
from invana.backend.graphs.graphs import Graph
from tests.conftest import Account

NEO4J = {"uri": os.environ.get("INVANA_TEST_NEO4J_URI", "bolt://localhost:7688"), "password": "testpassword"}
OLLAMA = os.environ.get("INVANA_TEST_OLLAMA_URL", "http://127.0.0.1:11435")
LLM = "qwen2.5:0.5b"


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


def _bearer(client: TestClient, account: Account) -> dict[str, str]:
    response = client.post("/api/auth/login", json={"username": account.username, "password": account.password})
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _setup(client: TestClient, add_user: Callable[..., Account], *, default: bool = True) -> tuple[str, dict, dict]:
    """A Graph with the model Air (airport) published, Ollama's LLM in use, and the assistant default set."""
    admin = _bearer(client, add_user("grace", role=Role.ADMIN))
    analyst = _bearer(client, add_user("ada"))
    db = client.post(
        "/api/connections", json={"name": "airways-db", "kind": "neo4j", "config": NEO4J}, headers=admin
    ).json()
    client.post("/api/graphs", json={"name": "airways", "connection_id": db["id"]}, headers=admin)
    graph = "/api/graphs/airways"
    client.post(f"{graph}/models/draft-from-data", json={"name": "Air", "labels": ["airport"]}, headers=admin)
    assert client.post(f"{graph}/models/Air/publish", json={}, headers=admin).status_code == 200
    llm = client.post(
        "/api/connections", json={"name": "ollama", "kind": "ollama", "config": {"url": OLLAMA}}, headers=admin
    ).json()
    client.patch(f"/api/connections/{llm['id']}/llms", json={"llms": {LLM: {"in_use": True}}}, headers=admin)
    if default:
        pick = {"assistant": {"connection_id": llm["id"], "llm": LLM}}
        assert client.put("/api/llm-defaults", json=pick, headers=admin).status_code == 200
    return graph, admin, analyst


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
    client: TestClient, add_user: Callable[..., Account], airports: None
) -> None:
    _setup(client, add_user)
    state = client.app.state

    async def as_analyst(name: str, args: dict) -> tuple[str, list[dict]]:
        async with state.database.session() as session:
            user = await session.scalar(select(User).where(User.username == "ada"))
            graph = await session.scalar(select(Graph).where(Graph.name == "airways"))
        principal = Principal(user.id, user.username, user.role, "access_token")
        result = await run_tool(
            ToolRun(state.database, state.connector_pool, principal, state.settings, None, graph.id), name, args
        )
        return result.text, result.blocks

    overview, _ = client.portal.call(as_analyst, "read_global_model", {})
    typed, _ = client.portal.call(as_analyst, "read_type", {"model": "Air", "type": "airport"})
    found, blocks = client.portal.call(as_analyst, "find_records", {"model": "Air", "type": "airport", "q": "Dub"})
    missing, _ = client.portal.call(as_analyst, "read_model", {"model": "Air"})

    assert json.loads(overview)["models"][0]["node_types"] == ["airport(code, name)"]
    assert json.loads(typed)["records"] == 2
    assert json.loads(found) == {"total": 1, "columns": ["code", "name"], "shown_to_the_person": True}
    assert blocks == [{"kind": "filters", "model": "Air", "type": "airport", "where": {}, "q": "Dub", "total": 1}]
    for text in (overview, typed, found, missing):
        assert "Dublin" not in text and "DUB" not in text and "SNN" not in text


def test_a_question_streams_its_tool_steps_and_answer_and_the_turn_is_kept(
    client: TestClient, add_user: Callable[..., Account], airports: None
) -> None:
    graph, _, analyst = _setup(client, add_user)
    at = f"{graph}/assistant/sessions"

    for _ in range(4):
        started = client.post(at, json={}, headers=analyst)
        assert started.status_code == 201, started.text
        session = started.json()
        events = _events(
            client, f"{at}/{session['id']}/turns", analyst, "Call read_global_model, then name the models."
        )
        if any(kind == "step" for kind, _ in events):
            break
    kept = client.get(f"{at}/{session['id']}", headers=analyst).json()
    listed = client.get(at, headers=analyst).json()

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


async def _running_turn(client: TestClient, session_id: str, username: str) -> int:
    """Save a turn as running, as a question does before its loop, without calling the LLM."""
    state = client.app.state
    async with state.database.session() as session:
        user = await session.scalar(select(User).where(User.username == username))
        graph = await session.scalar(select(Graph).where(Graph.name == "airways"))
    principal = Principal(user.id, user.username, user.role, "access_token")
    ctx = Context(state.database, state.connector_pool, state.settings, principal, None, graph)
    return (await begin(ctx, uuid.UUID(session_id), "Which airports?", [], None)).n


def test_no_llm_another_persons_session_and_a_running_turn_are_refused(
    client: TestClient, add_user: Callable[..., Account], airports: None
) -> None:
    graph, admin, analyst = _setup(client, add_user, default=False)
    at = f"{graph}/assistant/sessions"
    llm_id = next(c["id"] for c in client.get("/api/connections", headers=admin).json() if c["kind"] == "ollama")

    no_default = client.post(at, json={}, headers=analyst)
    off = client.post(at, json={"connection_id": llm_id, "llm": "nosuch:1b"}, headers=analyst)
    mine = client.post(at, json={"connection_id": llm_id, "llm": LLM}, headers=analyst).json()
    by_admin = client.get(f"{at}/{mine['id']}", headers=admin)
    turns = f"{at}/{mine['id']}/turns"
    n = client.portal.call(_running_turn, client, mine["id"], "ada")
    busy = client.post(turns, json={"question": "And again?"}, headers=analyst)
    stopped = client.post(f"{turns}/{n}/stop", headers=analyst)
    after = client.get(f"{at}/{mine['id']}", headers=analyst).json()

    assert [(r.status_code, r.json()["code"]) for r in (no_default, off)] == [(422, "assistant.no_llm")] * 2
    assert by_admin.status_code == 404
    assert (busy.status_code, busy.json()["code"]) == (409, "assistant.busy")
    assert stopped.status_code == 204
    assert [(t["n"], t["state"]) for t in after["turns"]] == [(1, "stopped")]
