"""Agents: each person's own, the four built-ins first with **Metadata only** as their job; a new one sees nothing
and is not run; runs carry the engine's counts and outlive their agent; a policy is drafted from its instructions;
the Access and Agents tools read the person's own policies, agents and runs.

Runs on the test Postgres; the Graph and the runs are written straight to it, so no graph database is touched. One
run goes to the e2e ``ollama`` (``qwen2.5:0.5b``), to end at its step limit.
"""

import asyncio
import json
import os
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from invana.backend.access.identity.models import Principal, User
from invana.backend.ai.sessions import Session, Turn, TurnState
from invana.backend.ai.tools import access, agents
from invana.backend.ai.tools.registry import ToolRun, call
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
                for state, refusal in ((StepState.SENT, None), (StepState.REFUSED, "access.tool_denied")):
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


def _left_running(settings: Settings, session_id: str) -> None:
    """A turn of the run still marked running, begun three seconds ago."""

    async def run() -> None:
        database = Database(settings)
        try:
            async with database.session() as session:
                session.add(
                    Turn(
                        session_id=session_id,
                        n=1,
                        question="Find",
                        state=TurnState.RUNNING,
                        created_at=datetime.now(UTC) - timedelta(seconds=3),
                    )
                )
        finally:
            await database.dispose()

    asyncio.run(run())


def test_the_four_built_ins_come_first_once_and_a_new_agent_sees_nothing_and_is_not_run(
    client: TestClient, settings: Settings, add_user: Callable[..., Account]
) -> None:
    me = _bearer(client, add_user("grace"))
    ada = _bearer(client, add_user("ada"))

    made = client.post("/api/agents", json={"name": "Records finder", "instructions": "Find records."}, headers=me)
    twice = client.post("/api/agents", json={"name": "Records finder"}, headers=me)
    not_a_skill = client.post("/api/agents", json={"name": "Odd", "skills": ["graph.write"]}, headers=me)
    listed = client.get("/api/agents", headers=me).json()
    again = client.get("/api/agents", headers=me).json()
    agent = made.json()["id"]
    renamed = client.put(f"/api/agents/{agent}", json={"name": "Explore"}, headers=me)
    _graph_and_runs(settings, "grace", agent)
    refused = client.post(f"/api/agents/{agent}/run", json={"graph": "care"}, headers=me)
    theirs = client.get(f"/api/agents/{agent}", headers=ada)
    explore = listed[0]["id"]
    kept = client.delete(f"/api/agents/{explore}", headers=me)
    tuned = client.put(f"/api/agents/{explore}", json={"name": "Explorer", "instructions": "Be brief."}, headers=me)
    counts = client.get("/api/agents/counts", headers=me).json()
    their_counts = client.get("/api/agents/counts", headers=ada).json()

    assert [(a["name"], a["builtin_key"], (a["job"] or {}).get("name")) for a in listed] == [
        ("Explore", "explore", "Metadata only"),
        ("Model", "model", "Metadata only"),
        ("Access", "access", "Metadata only"),
        ("Agents", "agents", "Metadata only"),
        ("Records finder", None, None),
    ]
    assert [a["id"] for a in again] == [a["id"] for a in listed]  # a second read makes none
    assert made.json()["skills"] == ["graph.read", "files"]
    assert (not_a_skill.status_code, not_a_skill.json()["code"]) == (422, "validation_failed")
    assert (twice.status_code, twice.json()["code"]) == (409, "agent.name_taken")
    assert (renamed.status_code, renamed.json()["code"]) == (409, "agent.name_taken")
    assert (refused.status_code, refused.json()["code"]) == (409, "agent.no_job")
    assert theirs.status_code == 404
    assert (kept.status_code, kept.json()["code"]) == (422, "validation_failed")
    assert (tuned.json()["name"], tuned.json()["instructions"], tuned.json()["builtin_key"]) == (
        "Explorer",
        "Be brief.",
        "explore",
    )
    assert tuned.json()["skills"] == ["graph.read", "boards", "model.propose", "files"]  # left out: kept
    assert (counts, their_counts) == ({"builtin": 4, "own": 1}, {"builtin": 4, "own": 0})


def test_runs_carry_the_engines_counts_and_read_agent_deleted_once_it_is_gone(
    client: TestClient, settings: Settings, add_user: Callable[..., Account]
) -> None:
    me = _bearer(client, add_user("grace"))
    agent = client.post("/api/agents", json={"name": "Helper"}, headers=me).json()["id"]
    _graph_and_runs(settings, "grace", agent)

    page = client.get("/api/agents/runs", params={"status": "refused"}, headers=me).json()
    conversations = client.get("/api/agents/runs", params={"source": "conversation"}, headers=me).json()
    one = client.get(f"/api/agents/runs/{page['runs'][0]['id']}", headers=me).json()
    _left_running(settings, page["runs"][0]["id"])  # its loop is gone: nothing else will time it
    stopped = client.post(f"/api/agents/runs/{page['runs'][0]['id']}/stop", headers=me)
    timed = client.get(f"/api/agents/runs/{page['runs'][0]['id']}", headers=me).json()["turns"][0]
    today = client.get("/api/agents", params={"since": "2000-01-01T00:00:00Z"}, headers=me).json()
    later = client.get("/api/agents/runs", params={"since": "2999-01-01T00:00:00Z"}, headers=me).json()
    helper = client.get(f"/api/agents/{agent}", headers=me).json()
    counted = helper["runs"]
    client.delete(f"/api/agents/{agent}", headers=me)
    after = client.get("/api/agents/runs", headers=me).json()["runs"][0]

    assert page["total"] == 1
    assert page["totals"] == {"runs": 1, "refused": 1, "running": 0, "waiting": 0}
    assert conversations["total"] == 1
    assert page["runs"][0]["source"] == "conversation"
    assert {k: page["runs"][0][k] for k in ("agent", "steps", "refused", "tokens_in")} == {
        "agent": "Helper",
        "steps": 2,
        "refused": 1,
        "tokens_in": 20,
    }
    assert stopped.status_code == 204 and timed["state"] == "stopped" and timed["took_ms"] >= 3000
    assert [(s["state"], s["refusal"]) for s in one["run_steps"]] == [("sent", None), ("refused", "access.tool_denied")]
    assert [s["line"] for s in one["run_steps"]] == ["the Graph · m · 10 tokens", "the Graph · m · refused by a policy"]
    assert (one["tokens"], one["by_kind"]["llm"], one["fell_back_to"], one["turns"]) == (20, 2, None, [])
    assert next(a for a in today if a["id"] == agent)["runs_since"] == 1
    assert later["total"] == 0  # nothing started after the window opens
    assert helper["in_effect"] == {"max_steps": 12, "max_tokens": 4096, "max_run_tokens": None}  # the person's
    assert (helper["fallback_connection"], helper["created_at"] is not None) == (None, True)
    assert counted == 1
    assert (after["agent"], after["agent_id"]) == ("agent deleted", None)


def test_a_run_that_ends_at_its_step_limit_keeps_the_limit_and_one_that_answers_keeps_none(
    client: TestClient, settings: Settings, add_user: Callable[..., Account], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("INVANA_EGRESS_ALLOW", "127.0.0.1")
    me = _bearer(client, add_user("grace"))
    url = os.environ.get("INVANA_TEST_OLLAMA_URL", "http://127.0.0.1:11435")
    llm = client.post(
        "/api/connections", json={"name": "ollama", "kind": "ollama", "config": {"url": url}}, headers=me
    ).json()["id"]
    client.patch(f"/api/connections/{llm}/llms", json={"llms": {"qwen2.5:0.5b": {"in_use": True}}}, headers=me)
    body = {"name": "Reader", "connection_id": llm, "llm": "qwen2.5:0.5b", "max_steps": 1}
    agent = client.post("/api/agents", json=body, headers=me).json()["id"]
    for name, to in (("Reader job", {"agent_id": agent}), ("Ollama cap", {"connection_id": llm})):
        policy = client.post("/api/policies", json={"name": name}, headers=me).json()["id"]
        client.post(f"/api/policies/{policy}/attachments", json=to, headers=me)
    _graph_and_runs(settings, "grace", agent)

    def done(task: str) -> dict:
        with client.stream("POST", f"/api/agents/{agent}/run", json={"graph": "care", "task": task}, headers=me) as r:
            lines = [line for line in r.iter_lines() if line.startswith("data:")]
        return json.loads(lines[-1][5:])

    limited = answered = None
    for _ in range(6):  # a 0.5B LLM samples: it may or may not call a tool
        ended = done("Call read_global_model, then name the models.")
        if ended["limit"] is None:
            answered = answered or ended
        else:
            limited = limited or ended
        if limited and answered:
            break
    runs = client.get("/api/agents/runs", params={"source": "run_it"}, headers=me).json()["runs"]
    turns = [t for r in runs for t in client.get(f"/api/agents/runs/{r['id']}", headers=me).json()["turns"]]

    assert limited is not None and (limited["state"], limited["limit"], limited["limit_at"]) == ("answered", "steps", 1)
    assert answered is None or answered["limit_at"] is None
    assert ("steps", 1) in {(t["limit"], t["limit_at"]) for t in turns}


def test_a_policy_is_drafted_from_the_instructions_with_its_tools_left_off(
    client: TestClient, settings: Settings, add_user: Callable[..., Account]
) -> None:
    admin = _bearer(client, add_user("grace"))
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
    assert draft["tools"] == [{"connection_id": hook, "tool": "send", "mode": "deny"}]
    assert draft["to_allow"] == ["alerts/send"]

    tabs = {"name": draft["name"], "tools": [{"connection_id": hook, "tool": "send", "mode": "allow"}]}
    made = client.post(
        "/api/policies", params={"drafted_for": agent["id"], "attach": "true"}, json=tabs, headers=admin
    ).json()
    no_agent = client.post("/api/policies", params={"attach": "true"}, json={**tabs, "name": "Loose"}, headers=admin)
    theirs = client.post("/api/agents", json={"name": "Theirs"}, headers=_bearer(client, add_user("ada"))).json()
    not_mine = client.post(
        "/api/policies", params={"drafted_for": theirs["id"]}, json={**tabs, "name": "Other"}, headers=admin
    )
    job = client.get(f"/api/agents/{agent['id']}", headers=admin).json()["job"]
    where = client.get(f"/api/agents/{agent['id']}/destinations", headers=admin).json()
    fits = client.get(f"/api/policies/{made['id']}/fits", headers=admin).json()
    covers = next(
        f
        for f in client.post("/api/policies/fit", json={"agent_id": agent["id"]}, headers=admin).json()
        if f["policy_id"] == made["id"]
    )["covers"]

    assert (job["policy_id"], job["drafted_for_it"]) == (made["id"], True)  # made and attached in one call
    assert (no_agent.status_code, no_agent.json()["code"]) == (422, "policy.invalid")
    assert draft["lines"] == 1
    pager = next(f for f in fits if f["agent_id"] == agent["id"])
    assert (pager["verdict"], pager["refused"]) == ("fits", [])
    assert theirs["id"] not in {f["agent_id"] for f in fits}  # only the caller's agents
    assert not_mine.status_code == 404  # another person's agent
    assert [(d["name"], d["kind"], d["cap"], d["gets"]) for d in where] == [("alerts", "mcp", None, "nothing")]
    assert covers == {"models": [], "paths": [], "tools": ["send"]}


def test_the_access_and_agents_tools_read_the_persons_own_policies_agents_and_runs(
    client: TestClient, settings: Settings, add_user: Callable[..., Account]
) -> None:
    me = _bearer(client, add_user("grace"))
    agent = client.post("/api/agents", json={"name": "Helper"}, headers=me).json()["id"]
    _graph_and_runs(settings, "grace", agent)
    state = client.app.state  # type: ignore[attr-defined]
    skills = frozenset({"access.read", "agents.read"})

    async def read() -> dict[str, Any]:
        async with state.database.session() as session:
            user = await session.scalar(select(User).where(User.username == "grace"))
        run = ToolRun(
            state.database, state.connector_pool, Principal(user.id, "grace", "t"), settings, None, skills=skills
        )
        texts = {
            name: json.loads((await call(run, name, args)).text)
            for name, args in (
                ("list_agents", {}),
                ("list_policies", {}),
                ("read_policy", {"policy": "Metadata only"}),
                ("check_access", {"agent": "Explore", "destination": "care"}),
                ("policy_impact", {"policy": "Metadata only", "fields": []}),
                ("read_activity", {"state": "refused"}),
                ("read_agent", {"agent": "Helper"}),
                ("list_runs", {"agent": "Helper"}),
            )
        }
        texts["read_run"] = json.loads((await call(run, "read_run", {"run": texts["list_runs"]["runs"][0]["id"]})).text)
        texts["openings"] = [await access.opening(run), await agents.opening(run)]
        return texts

    read_ = client.portal.call(read)

    assert read_["list_policies"]["policies"] == [
        {
            "name": "Metadata only",
            "attached": ["job of Explore", "job of Model", "job of Access", "job of Agents"],
            "graphs": ["care"],
            "built_in": True,
        }
    ]
    assert (read_["read_policy"]["built_in"], read_["read_policy"]["records"]) == (True, [])
    assert (read_["check_access"]["job"], read_["check_access"]["can_run"]) == ("Metadata only", False)
    assert read_["policy_impact"] == {"gains": []}
    assert [(s["agent"], s["refusal"]) for s in read_["read_activity"]["steps"]] == [("Helper", "access.tool_denied")]
    assert [(a["name"], a.get("built_in")) for a in read_["list_agents"]["agents"]] == [
        ("Explore", "explore"),
        ("Model", "model"),
        ("Access", "access"),
        ("Agents", "agents"),
        ("Helper", None),
    ]
    assert (read_["read_agent"]["skills"], read_["read_agent"]["job"]) == (["graph.read", "files"], None)
    assert read_["list_runs"]["total"] == 1 and "title" not in read_["list_runs"]["runs"][0]  # a title is a question
    assert [s.get("refusal") for s in read_["read_run"]["steps"]] == [None, "access.tool_denied"]
    assert read_["openings"][0].splitlines()[1] == "- Metadata only (built in): job of Explore, job of Model, " + (
        "job of Access, job of Agents"
    )
    assert "- Helper: no job, sees nothing; last run" in read_["openings"][1]
