"""The gateway: every step is written before it is sent, an agent needs a job and its destination a cap, and a
Masked value goes as a stand-in that is swapped back for the person and never leaks.

Runs on the test Postgres and the e2e ``ollama``; no graph database is touched.
"""

import asyncio
import os
from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text

from invana.backend.access.identity.models import User
from invana.backend.ai.agents import Agent, builtin_of
from invana.backend.ai.sessions import Session, clear_text
from invana.backend.connectors.connections import Connection
from invana.backend.core.config import Settings
from invana.backend.core.db import Database
from invana.backend.core.secrets import SecretBox
from invana.backend.graphs.graphs import Graph
from invana.backend.policies.errors import FieldRefused, Leak, NoCap, NoJob
from invana.backend.policies.gateway import Gateway, drop_old_partitions, ensure_partitions
from invana.backend.policies.models import (
    AccessPolicy,
    AttachedAs,
    Level,
    PolicyAttachment,
    RunStep,
    StandIn,
    StepFieldDaily,
    StepKind,
    StepState,
    StepText,
)
from tests.api.test_connections import _bearer
from tests.conftest import Account

OLLAMA = os.environ.get("INVANA_TEST_OLLAMA_URL", "http://127.0.0.1:11435")
LLM = "qwen2.5:0.5b"


@pytest.fixture(autouse=True)
def loopback(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INVANA_EGRESS_ALLOW", "127.0.0.1")


async def _setup(settings: Settings, username: str) -> tuple[Database, User, Connection, Graph, Session]:
    """A person, an uncapped LLM provider, a Graph on a connection never contacted, and one conversation."""
    database = Database(settings)
    async with database.session() as session:
        user = await session.scalar(select(User).where(User.username == username))
        provider = Connection(name="lab", kind="ollama", config={"url": OLLAMA}, secrets=b"", owner_id=user.id)
        store = Connection(name="care", kind="neo4j", config={}, secrets=b"", owner_id=user.id)
        session.add_all([provider, store])
        await session.flush()
        graph = Graph(name="care", owner_id=user.id, connection_id=store.id)
        session.add(graph)
        await session.flush()
        talk = Session(user_id=user.id, graph_id=graph.id, connection_id=provider.id, llm=LLM, title="")
        session.add(talk)
    return database, user, provider, graph, talk


def test_a_try_is_a_sent_llm_step_with_its_text_kept_encrypted_and_a_new_provider_sees_nothing(
    client: TestClient, settings: Settings, add_user: Callable[..., Account]
) -> None:
    owner = _bearer(client, add_user("grace"))
    body = {"name": "ollama", "kind": "ollama", "config": {"url": OLLAMA}}
    connection = client.post("/api/connections", json=body, headers=owner).json()["id"]
    client.patch(f"/api/connections/{connection}/llms", json={"llms": {LLM: {"in_use": True}}}, headers=owner)
    ask = {"llm": LLM, "messages": [{"role": "user", "text": "Say hi."}], "max_tokens": 8}

    answered = client.post(f"/api/connections/{connection}/generate", json=ask, headers=owner)

    async def read() -> tuple[RunStep, str, AttachedAs | None]:
        database = Database(settings)
        try:
            async with database.session() as session:
                step = await session.scalar(select(RunStep))
                kept = await session.scalar(select(StepText.text).where(StepText.step_id == step.id))
                cap = await session.scalar(
                    select(PolicyAttachment.kind).where(PolicyAttachment.connection_id == step.connection_id)
                )
                return step, SecretBox(settings.encryption_key).decrypt(kept)["text"], cap
        finally:
            await database.dispose()

    step, sent, cap = asyncio.run(read())
    assert answered.status_code == 200
    assert (step.kind, step.state, step.agent_id, step.private) == (StepKind.LLM, StepState.SENT, None, True)
    assert step.tokens_out > 0
    assert "Say hi." in sent
    assert cap is None  # no cap until the person gives it one


def test_an_agent_without_a_job_or_data_to_a_destination_without_a_cap_is_refused_and_the_refusal_is_a_step(
    settings: Settings, add_user: Callable[..., Account]
) -> None:
    add_user("ada")

    async def run() -> tuple[list[str], list[tuple[str | None, dict | None]], bool]:
        database, user, provider, graph, _ = await _setup(settings, "ada")
        codes = []
        try:
            async with database.session() as session:
                helper = Agent(user_id=user.id, name="Helper")
                session.add(helper)
                await session.flush()
                explore = await builtin_of(session, user.id, "explore")
                again = await builtin_of(session, user.id, "explore")
            box = SecretBox(settings.encryption_key)
            for agent_id in (helper.id, explore.id):
                gate = Gateway(database, box, settings.encryption_key, user_id=user.id, agent_id=agent_id, graph=graph)
                try:
                    await gate.open(StepKind.LLM, provider, LLM, sent="hi")
                except (NoJob, NoCap) as refused:
                    codes.append(refused.code)
            no_agent = Gateway(database, box, settings.encryption_key, user_id=user.id, agent_id=None, graph=graph)
            try:  # a field's name is the person's data, so it needs a cap even with no agent
                await no_agent.open(StepKind.LLM, provider, LLM, fields={"Care.Person.name": Level.METADATA_ONLY})
            except NoCap as refused:
                codes.append(refused.code)
            async with database.session() as session:
                rows = (await session.execute(select(RunStep.refusal, RunStep.refusal_detail))).all()
            return codes, [tuple(r) for r in rows], explore.id == again.id
        finally:
            await database.dispose()

    codes, rows, same = asyncio.run(run())
    assert codes == ["access.no_job", "access.no_cap", "access.no_cap"]  # Explore has the starter, the lab no cap
    assert sorted(r[0] for r in rows) == ["access.no_cap", "access.no_cap", "access.no_job"]
    assert {r[1]["side"] for r in rows} == {"job", "cap"}
    assert same


def test_a_stand_in_holds_for_the_session_is_swapped_back_never_leaks_and_goes_with_the_text(
    settings: Settings, add_user: Callable[..., Account]
) -> None:
    add_user("sam")

    async def run() -> dict[str, object]:
        database, user, provider, graph, talk = await _setup(settings, "sam")
        box = SecretBox(settings.encryption_key)
        async with database.session() as session:  # data goes only where a cap is
            cap = AccessPolicy(owner_id=user.id, name="Lab cap")
            session.add(cap)
            await session.flush()
            session.add(PolicyAttachment(policy_id=cap.id, connection_id=provider.id, kind=AttachedAs.CAP))
        try:

            def gate() -> Gateway:
                return Gateway(
                    database,
                    box,
                    settings.encryption_key,
                    user_id=user.id,
                    agent_id=None,
                    graph=graph,
                    session_id=talk.id,
                    turn_n=1,
                )

            first = gate()
            await first.begin()
            aisha = first.stand_ins.token("Care.Person.name", "Aisha Khan")
            same = first.stand_ins.token("Care.Person.name", "Aisha Khan")
            sam = first.stand_ins.token("Care.Person.name", "Sam Okafor")
            fields = {"Care.Patient.name": Level.MASKED}
            step = await first.open(StepKind.LLM, provider, LLM, fields=fields, sent=f"{aisha} and {sam}")
            await first.settle(step, StepState.SENT, tokens_in=3)
            again = await first.open(StepKind.LLM, provider, LLM, fields=fields, sent=aisha)
            await first.settle(again, StepState.SENT)

            later = gate()
            await later.begin()
            answer, flagged = later.stand_ins.swap_back(f"{aisha} saw PERSON_NAME_9")
            leaked = None
            try:
                await later.open(StepKind.LLM, provider, LLM, sent="Aisha Khan is due next week")
            except Leak as error:
                leaked = error.code
            async with database.session() as session:
                daily = await session.scalar(select(StepFieldDaily.steps))
                before = await session.scalar(select(func.count()).select_from(StandIn))
                await clear_text(session, [talk.id])
            async with database.session() as session:
                after = await session.scalar(select(func.count()).select_from(StandIn))
                texts = await session.scalar(select(func.count()).select_from(StepText))
            return {
                "tokens": (aisha, same, sam),
                "answer": answer,
                "flagged": flagged,
                "leaked": leaked,
                "daily": daily,
                "stand_ins": (before, after),
                "texts": texts,
            }
        finally:
            await database.dispose()

    out = asyncio.run(run())
    assert out["tokens"] == ("PERSON_NAME_1", "PERSON_NAME_1", "PERSON_NAME_2")
    assert out["answer"] == "Aisha Khan saw PERSON_NAME_9"
    assert out["flagged"] == ["PERSON_NAME_9"]
    assert out["leaked"] == "access.leak"
    assert out["daily"] == 2  # two sent steps carried the field: one roll-up row
    assert out["stand_ins"] == (2, 0)
    assert out["texts"] == 0


def test_once_a_query_sends_a_readable_value_a_later_step_to_a_cap_that_hides_it_is_refused(
    settings: Settings, add_user: Callable[..., Account]
) -> None:
    add_user("sam")

    async def run() -> tuple[str, str, set[str]]:
        database, user, provider, graph, talk = await _setup(settings, "sam")
        box = SecretBox(settings.encryption_key)
        async with database.session() as session:  # a cap that reads nothing
            cap = AccessPolicy(owner_id=user.id, name="Lab cap")
            session.add(cap)
            await session.flush()
            session.add(PolicyAttachment(policy_id=cap.id, connection_id=provider.id, kind=AttachedAs.CAP))
        try:

            def gate() -> Gateway:
                key = settings.encryption_key
                return Gateway(database, box, key, user_id=user.id, agent_id=None, graph=graph, session_id=talk.id)

            first = gate()
            await first.begin()
            query = await first.open(StepKind.QUERY, None, "find_records", sent="Care.Patient")
            await first.settle(query, StepState.SENT, rows=1, values={"Care.Patient.name": Level.READABLE})
            later = gate()  # the next turn: it holds what earlier turns were sent
            await later.begin()
            with pytest.raises(FieldRefused) as refused:
                await later.open(StepKind.LLM, provider, LLM, sent="And the next one?")
            return refused.value.code, refused.value.extra["target"], later.held
        finally:
            await database.dispose()

    assert asyncio.run(run()) == ("access.field", "Care.Patient.name", {"Care.Patient.name"})


def test_the_sweep_makes_the_coming_days_and_drops_the_old_ones(settings: Settings) -> None:
    async def run() -> tuple[int, int, int]:
        database = Database(settings)
        try:
            async with database.session() as session:
                await session.execute(
                    text(
                        'CREATE TABLE IF NOT EXISTS "step_fields_20200101" PARTITION OF step_fields '
                        "FOR VALUES FROM ('2020-01-01') TO ('2020-01-02')"
                    )
                )
                made = await ensure_partitions(session)
                remade = await ensure_partitions(session)
                dropped = await drop_old_partitions(session, 30)
            return made, remade, dropped
        finally:
            await database.dispose()

    made, remade, dropped = asyncio.run(run())
    assert made >= 0
    assert remade == 0
    assert dropped == 1
