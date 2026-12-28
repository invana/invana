"""Seed Activity steps for the `e2e` user: ten fields carried often, one carried once, and one step sixty days old.
Run with the engine's `uv run python`; it replaces what it made before and prints the seeded agent's id. With
`clean`, it only removes it."""

import asyncio
import sys
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select

import invana.backend.models  # noqa: F401 — every table, so foreign keys resolve
from invana.backend.access.identity.models import User
from invana.backend.ai.agents import Agent
from invana.backend.connectors.connections import Connection
from invana.backend.core.config import get_settings
from invana.backend.core.db import Database
from invana.backend.core.secrets import SecretBox
from invana.backend.policies.models import Level, RunStep, StepField, StepFieldDaily, StepKind, StepState

NAME = "e2e-activity"
COMMON = [f"E2ECommon.Record.f{n}" for n in range(10)]
RARE = "E2ERare.Record.field"
OLD = "E2EOld.Record.kept"


async def main() -> None:
    settings = get_settings()
    database = Database(settings)
    async with database.session() as session:
        user = await session.scalar(select(User).where(User.username == "e2e"))
        agents = select(Agent.id).where(Agent.user_id == user.id, Agent.name == NAME)
        await session.execute(delete(RunStep).where(RunStep.agent_id.in_(agents)))
        await session.execute(delete(StepFieldDaily).where(StepFieldDaily.agent_id.in_(agents)))
        await session.execute(delete(Agent).where(Agent.user_id == user.id, Agent.name == NAME))
        await session.execute(delete(Connection).where(Connection.owner_id == user.id, Connection.name == NAME))
        if "clean" not in sys.argv:
            agent = Agent(user_id=user.id, name=NAME)
            connection = Connection(
                name=NAME,
                kind="ollama",
                config={"url": "http://127.0.0.1:11435"},
                secrets=SecretBox(settings.encryption_key).encrypt({}),
                owner_id=user.id,
            )
            session.add_all([agent, connection])
            await session.flush()
            now = datetime.now(UTC)
            seeded = [(field, now, 1000) for field in COMMON]
            seeded += [(RARE, now, 1), (OLD, now - timedelta(days=60), 1)]
            for field, at, steps in seeded:
                step = RunStep(
                    user_id=user.id,
                    agent_id=agent.id,
                    connection_id=connection.id,
                    kind=StepKind.LLM,
                    name="e2e-llm",
                    private=True,
                    state=StepState.SENT,
                    created_at=at,
                )
                session.add(step)
                await session.flush()
                session.add_all(
                    [
                        StepField(step_id=step.id, day=at.date(), target=field, level=Level.READABLE),
                        StepFieldDaily(
                            day=at.date(),
                            agent_id=agent.id,
                            connection_id=connection.id,
                            private=True,
                            target=field,
                            level=Level.READABLE,
                            steps=steps,
                        ),
                    ]
                )
            print(agent.id)
    await database.dispose()


asyncio.run(main())
