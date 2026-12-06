"""Seed two conversations for the `e2e` user, one still running and one settled: two turns, the LLM's rounds, a refused call, a proposal the person
accepted ten seconds after the answer and idle time between the turns. Run with the engine's `uv run python`;
safe to run again: it replaces the conversation it made."""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select

import invana.backend.models  # noqa: F401 — every table, so foreign keys resolve
from invana.backend.access.identity.models import User
from invana.backend.ai.agents import builtin_of
from invana.backend.ai.proposals import Proposal, ProposalStep, StepState
from invana.backend.ai.sessions import Session, Turn, TurnState
from invana.backend.core.config import get_settings
from invana.backend.core.db import Database
from invana.backend.graphs.graphs import Graph

TITLE = "E2E trace seed"
RUNNING = "E2E running seed"


def call(name, summary, started, took, round_, outcome="ok", writes=False):
    return {
        "name": name,
        "arguments": {},
        "outcome": outcome,
        "took_ms": took,
        "started_ms": started,
        "round": round_,
        "summary": summary,
        "result": "",
        "writes": writes,
        "rows": 0,
        "went_in": "{}",
        "policy": "proposes; nothing changes until the person accepts" if writes else "reads as the person",
        "came_back": outcome,
        "llm_saw": outcome,
        "llm_chars": len(outcome),
        "tokens_in": 100,
        "tokens_out": 10,
    }


def think(round_, started, took, tool_calls):
    return {
        "round": round_,
        "started_ms": started,
        "took_ms": took,
        "tokens_in": 100,
        "tokens_out": 10,
        "tool_calls": tool_calls,
    }


async def main() -> None:
    database = Database(get_settings())
    base = datetime.now(UTC) - timedelta(minutes=10)
    async with database.session() as session:
        user = await session.scalar(select(User).where(User.username == "e2e"))
        graph = await session.scalar(select(Graph).where(Graph.owner_id == user.id).limit(1))
        await session.execute(delete(Session).where(Session.user_id == user.id, Session.title.in_([TITLE, RUNNING])))
        explore = await builtin_of(session, user.id, "explore")
        row = Session(user_id=user.id, graph_id=graph.id, agent_id=explore.id, llm="e2e-llm", title=TITLE)
        session.add(row)
        await session.flush()
        proposal_id = uuid.uuid4()
        first = Turn(
            session_id=row.id,
            n=1,
            question="Add a rank to airports",
            state=TurnState.ANSWERED,
            took_ms=20_000.0,
            created_at=base,
            tokens_in=300,
            tokens_out=30,
            rounds=[think(0, 200, 3000, 2), think(1, 9000, 4000, 1), think(2, 15_000, 5000, 0)],
            tools=[
                call("read_model", "model Air", 3200, 700, 0),
                call("read_records", "route from LHR · refused", 4000, 200, 0, outcome="denied_by_world"),
                call("propose_step", "add Air.airport.rank", 13_000, 1100, 1, writes=True),
            ],
            blocks=[{"kind": "proposal", "id": str(proposal_id), "summary": "Add a rank", "steps": []}],
        )
        second = Turn(
            session_id=row.id,
            n=2,
            question="Thanks, now count the airports",
            state=TurnState.ANSWERED,
            took_ms=6000.0,
            created_at=base + timedelta(seconds=60),
            tokens_in=100,
            tokens_out=10,
            rounds=[think(0, 60_200, 3000, 1), think(1, 64_000, 2000, 0)],
            tools=[call("read_records", "count airport", 63_200, 800, 0)],
        )
        live = Session(user_id=user.id, graph_id=graph.id, agent_id=explore.id, llm="e2e-llm", title=RUNNING)
        session.add(live)
        await session.flush()
        session.add(
            Turn(
                session_id=live.id,
                n=1,
                question="Count the routes",
                state=TurnState.RUNNING,
                took_ms=0.0,
                created_at=datetime.now(UTC) - timedelta(minutes=1),
                rounds=[think(0, 200, 3000, 1)],
                tools=[call("read_model", "model Air", 3200, 700, 0)],
            )
        )
        session.add_all([first, second])
        await session.flush()
        session.add(
            Proposal(id=proposal_id, session_id=row.id, turn_id=first.id, graph_id=graph.id, summary="Add a rank")
        )
        await session.flush()
        session.add(
            ProposalStep(
                proposal_id=proposal_id,
                n=1,
                kind="property.add",
                target={},
                state=StepState.ACCEPTED,
                decided_at=base + timedelta(seconds=30),
            )
        )
    await database.dispose()


asyncio.run(main())
