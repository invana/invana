"""Hidden from the LLM: a model the person sees and the LLM's cap leaves out is named to the person, never to the LLM.

Runs against ``neo4j`` (the model Air, published from two airports, and Landscape, published with one Company type) and
Postgres; Ollama's LLM is capped by a policy that covers Air alone, so Landscape is hidden from it by the cap. A turn is
driven through the runtime without asking the LLM, so its prompt and tool answers are read exactly.
"""

import uuid
from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from invana.backend.access.identity.models import Principal, User
from invana.backend.ai.prompt import HIDDEN_NOTE
from invana.backend.ai.runtime import Begun, Context, Loop, _answer_calls, _hidden_block, begin
from invana.backend.ai.sessions import Session
from invana.backend.ai.tools.registry import ToolRun, call
from invana.backend.connectors.sources.llm.base import Conversed, ToolCall
from invana.backend.core.errors import NotFound
from invana.backend.graphs.graphs import Graph
from invana.backend.policies.models import RunStep, StepState
from tests.api.test_assistant import LLM, OLLAMA, SESSIONS, _builtin, _setup, _start, airports, loopback  # noqa: F401 — fixtures
from tests.conftest import Account

pytestmark = pytest.mark.usefixtures("loopback", "airports")


def _landscape_capped_out(client: TestClient, add_user: Callable[..., Account]) -> tuple[dict, str]:
    """Air and Landscape published in airways; Ollama capped by "Airways only", which covers Air alone. Answers the
    person's headers and a session of the Model assistant."""
    graph, admin, _ = _setup(client, add_user)
    client.post(f"{graph}/models", json={"name": "Landscape"}, headers=admin)
    company = {"name": "Company", "properties": [{"name": "name", "key": True}]}
    client.post(f"{graph}/models/Landscape/draft/node-types", json=company, headers=admin)
    assert client.post(f"{graph}/models/Landscape/publish", json={"note": "t"}, headers=admin).status_code == 200
    session = _start(client, admin, _builtin(client, admin, "model")).json()
    assert (
        client.get(f"{SESSIONS}/{session['id']}", headers=admin).json()["hidden"]["items"] == []
    )  # Metadata only: both
    cap = client.post(
        "/api/policies",
        json={"name": "Airways only", "models": [{"graph": "airways", "model": "Air", "default_level": "readable"}]},
        headers=admin,
    ).json()["id"]
    ollama = next(c["id"] for c in client.get("/api/connections", headers=admin).json() if c["name"] == "ollama")
    client.post(f"/api/policies/{cap}/attachments", json={"connection_id": ollama}, headers=admin)
    return admin, session["id"]


async def _turn(client: TestClient, session_id: str, calls: list[ToolCall]) -> tuple[Begun, Loop]:
    """Begin a turn of the session as grace and answer ``calls`` as the runtime would, without asking the LLM."""
    state = client.app.state
    async with state.database.session() as session:
        user = await session.scalar(select(User).where(User.username == "grace"))
        graph = await session.scalar(select(Graph).where(Graph.name == "airways"))
    ctx = Context(state.database, state.connector_pool, state.settings, Principal(user.id, "grace", "t"), None, graph)
    begun = await begin(ctx, uuid.UUID(session_id), "Add a Company type", [], None)
    loop = Loop(messages=list(begun.messages))
    loop.carried, loop.hidden = begun.carried, begun.hidden
    loop.answer = Conversed(llm="t", text="", tool_calls=calls, tokens_in=0, tokens_out=0, stop="tool_calls")
    loop.pending = list(calls)
    async for _ in _answer_calls(ctx, begun, loop, 0.0):
        pass
    return begun, loop


async def _refused(client: TestClient, session_id: str) -> list[tuple[str, str | None, dict[str, Any] | None]]:
    async with client.app.state.database.session() as session:
        found = await session.execute(
            select(RunStep.name, RunStep.refusal, RunStep.refusal_detail).where(
                RunStep.session_id == uuid.UUID(session_id), RunStep.state == StepState.REFUSED
            )
        )
        return [tuple(r) for r in found]


def test_a_session_whose_cap_leaves_out_a_model_answers_it_as_hidden_naming_the_cap_and_the_llms_that_reach_it(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    admin, session_id = _landscape_capped_out(client, add_user)
    other = client.post(
        "/api/connections", json={"name": "ollama-2", "kind": "ollama", "config": {"url": OLLAMA}}, headers=admin
    ).json()
    client.patch(f"/api/connections/{other['id']}/llms", json={"llms": {LLM: {"in_use": True}}}, headers=admin)
    starter = next(p["id"] for p in client.get("/api/policies", headers=admin).json() if p["builtin"])
    client.post(f"/api/policies/{starter}/attachments", json={"connection_id": other["id"]}, headers=admin)

    hidden = client.get(f"{SESSIONS}/{session_id}", headers=admin).json()["hidden"]
    model = _builtin(client, admin, "model")
    before = client.get("/api/assistant/hidden", params={"agent": model, "graph": "airways"}, headers=admin).json()
    nothing = client.post("/api/policies", json={"name": "Nothing", "models": []}, headers=admin).json()["id"]
    ollama = next(c["id"] for c in client.get("/api/connections", headers=admin).json() if c["name"] == "ollama")
    client.post(f"/api/policies/{nothing}/attachments", json={"connection_id": ollama}, headers=admin)
    every = client.get(f"{SESSIONS}/{session_id}", headers=admin).json()["hidden"]

    assert [{k: v for k, v in h.items() if k != "policy_id"} for h in hidden["items"]] == [
        {"model": "Landscape", "type": None, "side": "cap", "policy": "Airways only", "connection": "ollama"}
    ]
    assert hidden["every"] is False
    assert [(c["connection"], c["llm"]) for c in hidden["llms"]] == [("ollama-2", LLM)]  # Metadata only covers it
    assert before == hidden  # a new conversation warns before its first question, as the session does
    assert every["every"] is True and {h["model"] for h in every["items"]} == {"Air", "Landscape"}


def test_a_read_of_a_hidden_model_is_not_found_to_the_llm_and_a_refused_step_and_a_block_for_the_person(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    _, session_id = _landscape_capped_out(client, add_user)
    calls = [ToolCall(id="1", name="read_model", arguments={"model": "Landscape"})]

    begun, loop = client.portal.call(_turn, client, session_id, calls)
    refused = client.portal.call(_refused, client, session_id)

    answered = loop.messages[-1].text
    assert answered.startswith("not_found") and answered.endswith(HIDDEN_NOTE)
    assert HIDDEN_NOTE in loop.messages[0].text  # the session opened with something hidden
    sent = "\n".join(m.text for m in loop.messages[1:])  # the person's own words may name it; Invana's never do
    assert "Landscape" not in loop.messages[0].text and sent.count("Landscape") == 1  # the not-found echoes the ask
    assert [(h["model"], h["side"]) for h in loop.hidden] == [("Landscape", "cap")]
    block = _hidden_block(begun, loop.hidden)
    assert (block["kind"], block["llm"]["connection"], block["agent"]) == ("hidden", "ollama", "Model")
    assert [(name, code, detail["target"], detail["side"]) for name, code, detail in refused] == [
        ("read_model", "access.hidden", "Landscape", "cap")
    ]


def test_propose_on_a_hidden_model_is_not_found_and_recorded_and_on_a_covered_one_is_proposed(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    admin, session_id = _landscape_capped_out(client, add_user)
    other = _start(client, admin, _builtin(client, admin, "model")).json()["id"]

    async def propose(on: str, model: str) -> tuple[ToolRun, str]:
        state = client.app.state
        async with state.database.session() as session:
            user = await session.scalar(select(User).where(User.username == "grace"))
            row = await session.get(Session, uuid.UUID(on))
            graph = await session.get(Graph, row.graph_id)
        principal = Principal(user.id, "grace", "t")
        ctx = Context(state.database, state.connector_pool, state.settings, principal, None, graph)
        begun = await begin(ctx, row.id, "Change it", [], None)
        run = ToolRun(
            state.database, state.connector_pool, ctx.principal, state.settings, None, graph.id, begun.session_id,
            begun.turn_id, reach=begun.reach, gate=begun.gate, destination=begun.destination, skills=begun.skills,
            agent_id=row.agent_id,
        )  # fmt: skip
        step = {"kind": "property.add", "model": model, "type": "airport", "args": {"name": "iata"}}
        try:
            return run, (await call(run, "propose", {"summary": "Add iata", "steps": [step]})).result
        except NotFound as error:
            return run, error.code

    (hidden, refusal), (covered, proposed) = (
        client.portal.call(propose, session_id, "Landscape"),
        client.portal.call(propose, other, "Air"),
    )
    refused = client.portal.call(_refused, client, session_id)

    assert (refusal, proposed) == ("not_found", "1 step")
    assert [h["model"] for h in hidden.hidden] == ["Landscape"] and covered.hidden == []
    assert [(name, code) for name, code, _ in refused] == [("propose", "access.hidden")]


def test_fix_writes_invanas_step_adding_the_hidden_model_and_accepting_it_shows_the_model(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    admin, session_id = _landscape_capped_out(client, add_user)

    fix = client.post(f"{SESSIONS}/{session_id}/hidden/fix", json={"model": "Landscape"}, headers=admin).json()
    again = client.post(f"{SESSIONS}/{session_id}/hidden/fix", json={"model": "Landscape"}, headers=admin).json()
    listed = client.get(f"{SESSIONS}/{session_id}/fixes", headers=admin).json()
    turns = client.get(f"{SESSIONS}/{session_id}", headers=admin).json()["turns"]
    accepted = client.post(f"/api/assistant/proposals/{fix['id']}/steps/1/accept", headers=admin)
    hidden = client.get(f"{SESSIONS}/{session_id}", headers=admin).json()["hidden"]["items"]

    assert (fix["author"], fix["turn_id"], turns) == ("invana", None, [])  # no LLM was asked: no turn
    [step] = fix["steps"]
    assert (step["kind"], step["target"]["policy"], step["state"]) == ("policy.change", "Airways only", "open")
    assert {"graph": "airways", "model": "Landscape", "default_level": "metadata_only"} in step["args"]["models"]
    assert again["id"] == fix["id"] and [f["id"] for f in listed] == [fix["id"]]  # one open Fix per model
    assert accepted.status_code == 200 and hidden == []


def test_fix_on_a_model_the_session_does_not_hide_is_not_found(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    admin, session_id = _landscape_capped_out(client, add_user)

    answer = client.post(f"{SESSIONS}/{session_id}/hidden/fix", json={"model": "Air"}, headers=admin)

    assert answer.status_code == 404
    assert client.get(f"{SESSIONS}/{session_id}/fixes", headers=admin).json() == []
