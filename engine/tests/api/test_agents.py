"""Agents: each person's own, the Assistant first with **Metadata only** as its job; a new one sees nothing and is
not run; runs carry the engine's counts and outlive their agent; a policy is drafted from its instructions.

Runs on the test Postgres alone; the Graph and the runs are written straight to it, so no graph database or LLM is
touched.
"""

import asyncio
from collections.abc import Callable

from fastapi.testclient import TestClient
from sqlalchemy import select

from invana.backend.access.identity.models import User
from invana.backend.ai.sessions import Session
from invana.backend.connectors.connections import Connection
from invana.backend.core.config import Settings
from invana.backend.core.db import Database
from invana.backend.graphs.graphs import Graph
from invana.backend.policies.models import RunStep, StepKind, StepState
from tests.api.test_connections import _bearer
from tests.conftest import Account


def _graph_and_runs(settings: Settings, username: str, agent_id: str) -> None:
    """A Graph on a connection never contacted, and one run of the agent with a sent and a refused step."""

    async def run() -> None:
        database = Database(settings)
        try:
            async with database.session() as session:
                user = await session.scalar(select(User).where(User.username == username))
                store = Connection(name="care", kind="neo4j", config={}, secrets=b"", owner_id=user.id)
                session.add(store)
                await session.flush()
                graph = Graph(name="care", owner_id=user.id, connection_id=store.id)
                session.add(graph)
                await session.flush()
                talk = Session(
                    user_id=user.id, graph_id=graph.id, connection_id=None, llm="m", title="Find", agent_id=agent_id
                )
                session.add(talk)
                await session.flush()
                for state, refusal in ((StepState.SENT, None), (StepState.REFUSED, "access.tool_off")):
                    session.add(
                        RunStep(
                            session_id=talk.id,
                            user_id=user.id,
                            agent_id=agent_id,
                            kind=StepKind.LLM,
                            name="m",
                            state=state,
                            refusal=refusal,
                            tokens_in=10,
                        )
                    )
        finally:
            await database.dispose()

    asyncio.run(run())


def test_the_assistant_comes_first_with_the_starter_and_a_new_agent_sees_nothing_and_is_not_run(
    client: TestClient, settings: Settings, add_user: Callable[..., Account]
) -> None:
    me = _bearer(client, add_user("grace"))
    ada = _bearer(client, add_user("ada"))

    made = client.post("/api/agents", json={"name": "Records finder", "instructions": "Find records."}, headers=me)
    twice = client.post("/api/agents", json={"name": "Records finder"}, headers=me)
    listed = client.get("/api/agents", headers=me).json()
    agent = made.json()["id"]
    _graph_and_runs(settings, "grace", agent)
    refused = client.post(f"/api/agents/{agent}/run", json={"graph": "care"}, headers=me)
    theirs = client.get(f"/api/agents/{agent}", headers=ada)
    assistant = listed[0]["id"]
    kept = client.delete(f"/api/agents/{assistant}", headers=me)

    assert [(a["name"], a["builtin"], (a["job"] or {}).get("name")) for a in listed] == [
        ("Assistant", True, "Metadata only"),
        ("Records finder", False, None),
    ]
    assert (twice.status_code, twice.json()["code"]) == (409, "agent.name_taken")
    assert (refused.status_code, refused.json()["code"]) == (409, "agent.no_job")
    assert theirs.status_code == 404
    assert kept.status_code == 422


def test_runs_carry_the_engines_counts_and_read_agent_deleted_once_it_is_gone(
    client: TestClient, settings: Settings, add_user: Callable[..., Account]
) -> None:
    me = _bearer(client, add_user("grace"))
    agent = client.post("/api/agents", json={"name": "Helper"}, headers=me).json()["id"]
    _graph_and_runs(settings, "grace", agent)

    page = client.get("/api/agents/runs", params={"status": "refused"}, headers=me).json()
    conversations = client.get("/api/agents/runs", params={"source": "conversation"}, headers=me).json()
    one = client.get(f"/api/agents/runs/{page['runs'][0]['id']}", headers=me).json()
    counted = client.get(f"/api/agents/{agent}", headers=me).json()["runs"]
    client.delete(f"/api/agents/{agent}", headers=me)
    after = client.get("/api/agents/runs", headers=me).json()["runs"][0]

    assert page["total"] == 1
    assert page["totals"] == {"runs": 1, "refused": 1, "running": 0}
    assert conversations["total"] == 1
    assert page["runs"][0]["source"] == "conversation"
    assert {k: page["runs"][0][k] for k in ("agent", "steps", "refused", "tokens_in")} == {
        "agent": "Helper",
        "steps": 2,
        "refused": 1,
        "tokens_in": 20,
    }
    assert [(s["state"], s["refusal"]) for s in one["run_steps"]] == [("sent", None), ("refused", "access.tool_off")]
    assert counted == 1
    assert (after["agent"], after["agent_id"]) == ("agent deleted", None)


def test_a_policy_is_drafted_from_the_instructions_with_its_tools_left_off(
    client: TestClient, settings: Settings, add_user: Callable[..., Account]
) -> None:
    admin = _bearer(client, add_user("grace", admin=True))
    hook = client.post(
        "/api/connections",
        json={"name": "alerts", "kind": "webhook", "config": {"url": "https://example.com/hook"}},
        headers=admin,
    ).json()["id"]

    async def switch() -> None:
        database = Database(settings)
        try:
            async with database.session() as session:
                (await session.get(Connection, hook)).tool_access = {"send": True}
        finally:
            await database.dispose()

    asyncio.run(switch())
    agent = client.post("/api/agents", json={"name": "Pager", "instructions": "Send an alert."}, headers=admin).json()

    draft = client.post("/api/policies/suggest", json={"agent_id": agent["id"]}, headers=admin).json()

    assert (draft["name"], draft["source"]) == ("Pager job", "names")  # no LLM for drafting: the names it spells out
    assert draft["tools"] == [{"connection_id": hook, "tool": "send", "on": False}]
    assert draft["to_switch_on"] == ["alerts/send"]
