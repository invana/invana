"""Seed a cap to raise for the `e2e` user, over a file store in the e2e `s3`: the cap `e2e Cloud safe` on a Cloud LLM
and two servers, five agents, and one agent's runs refused at a path the cap keeps None. Run with the engine's
`uv run python`:

    seed_raise.py seed    replace whatever an earlier run left, and make it
    seed_raise.py join    another agent starts sending to the capped LLM
    seed_raise.py clean   take it all away
"""

import asyncio
import sys

import boto3
from sqlalchemy import delete, select

import invana.backend.models  # noqa: F401 — every table, so foreign keys resolve
from invana.backend.access.identity.models import Principal, User
from invana.backend.access.record.recorder import AccessContext
from invana.backend.ai.agents import Agent
from invana.backend.ai.sessions import Session
from invana.backend.connectors.connections import Connection
from invana.backend.core.config import get_settings
from invana.backend.core.db import Database, utcnow
from invana.backend.core.secrets import SecretBox
from invana.backend.policies.models import AccessPolicy, RunStep, StepKind, StepState
from invana.backend.policies.store import PolicyIn, attach, save_policy

SHEETS = "cases/**/charge-sheet.pdf"
S3 = {
    "endpoint_url": "http://localhost:9002",
    "access_key_id": "invana-test",
    "secret_access_key": "testpassword",
}
BUCKET = "e2e-raise"
FILES = [
    *(f"cases/2026/{n}/charge-sheet.pdf" for n in range(2)),
    *(f"cases/2025/{n}/charge-sheet.pdf" for n in range(3)),
    "cases/2026/0/notes.pdf",
]
LLMS = ("e2e-anthropic", "e2e-ollama-home")
SERVERS = ("e2e-slack", "e2e-tavily")
CAP = "e2e Cloud safe"
JOBS = {  # agent: (its LLM, its paths, its servers)
    "e2e-summariser": (LLMS[0], {SHEETS: "read"}, ()),
    "e2e-assistant": (LLMS[0], {"cases/**": "read"}, SERVERS),
    "e2e-digest": (LLMS[1], {"cases/2026/**": "read"}, ()),
    "e2e-reminder": (LLMS[1], {}, SERVERS[:1]),
}


def store() -> None:
    s3 = boto3.client(
        "s3",
        endpoint_url=S3["endpoint_url"],
        aws_access_key_id=S3["access_key_id"],
        aws_secret_access_key=S3["secret_access_key"],
        region_name="us-east-1",
    )
    if BUCKET not in [b["Name"] for b in s3.list_buckets()["Buckets"]]:
        s3.create_bucket(Bucket=BUCKET)
    for key in FILES:
        s3.put_object(Bucket=BUCKET, Key=key, Body=b"text")


async def clean(session, user) -> None:
    await session.execute(delete(Agent).where(Agent.user_id == user.id, Agent.name.in_(JOBS)))
    await session.execute(delete(Session).where(Session.user_id == user.id, Session.title == CAP))
    names = ("e2e-case-store", *LLMS, *SERVERS)
    await session.execute(delete(Connection).where(Connection.owner_id == user.id, Connection.name.in_(names)))
    policies = (CAP, *(f"{name} job" for name in JOBS))
    await session.execute(delete(AccessPolicy).where(AccessPolicy.owner_id == user.id, AccessPolicy.name.in_(policies)))


async def seed(session, user, box: SecretBox) -> None:
    me = Principal(user.id, user.username, "access_token", auth_time=utcnow())
    context = AccessContext(method="POST", path="/seed", request_id="seed")

    async def connection(name, kind, config, secrets=None, **more):
        row = Connection(
            name=name, kind=kind, config=config, secrets=box.encrypt(secrets or {}), owner_id=user.id, **more
        )
        session.add(row)
        await session.flush()
        return row.id

    settings = {"bucket": BUCKET, "endpoint_url": S3["endpoint_url"], "access_key_id": S3["access_key_id"]}
    files = await connection("e2e-case-store", "s3", settings, {"secret_access_key": S3["secret_access_key"]})
    at = {}
    for name, url in zip(LLMS, ("https://example.com/v1", "http://localhost:11435/v1"), strict=True):
        at[name] = await connection(name, "openai-compatible", {"url": url}, llm_access={"m": {"in_use": True}})
    for name in SERVERS:
        at[name] = await connection(name, "webhook", {"url": "https://example.com/hook"})

    def paths(given):
        return [{"connection_id": files, "path": p, "access": a} for p, a in given.items()]

    cap = await save_policy(session, me, context, PolicyIn(name=CAP, paths=paths({SHEETS: "none"})))
    for name in (LLMS[0], *SERVERS):
        await attach(session, me, context, cap.id, connection_id=at[name])
    for name, (llm, given, servers) in JOBS.items():
        agent = Agent(user_id=user.id, name=name, connection_id=at[llm], llm="m", skills=["files"])
        session.add(agent)
        await session.flush()
        tools = [{"connection_id": at[s], "tool": "send", "mode": "allow"} for s in servers]
        job = await save_policy(session, me, context, PolicyIn(name=f"{name} job", paths=paths(given), tools=tools))
        await attach(session, me, context, job.id, agent_id=agent.id)
        if name == "e2e-summariser":
            await refused(session, user, agent, job.id, cap.id, files)


async def refused(session, user, agent, job_id, cap_id, files) -> None:
    """Three runs, each an LLM step and a charge sheet the cap refused."""
    for n in range(3):
        talk = Session(user_id=user.id, agent_id=agent.id, connection_id=agent.connection_id, llm="m", title=CAP)
        session.add(talk)
        await session.flush()
        of_run = {"session_id": talk.id, "user_id": user.id, "agent_id": agent.id}
        of_run |= {"job_policy_id": job_id, "cap_policy_id": cap_id, "private": False}
        session.add(
            RunStep(**of_run, kind=StepKind.LLM, connection_id=agent.connection_id, name="m", state=StepState.SENT)
        )
        await session.flush()
        path = FILES[n]
        why = {"detail": "Not Read.", "side": "cap", "policy_id": str(cap_id), "policy": CAP, "target": path}
        session.add(
            RunStep(
                **of_run,
                kind=StepKind.FILE_READ,
                connection_id=files,
                name=path,
                state=StepState.REFUSED,
                refusal="access.path",
                refusal_detail=why,
            )
        )


async def main(act: str) -> None:
    settings = get_settings()
    database = Database(settings)
    async with database.session() as session:
        user = await session.scalar(select(User).where(User.username == "e2e"))
        if act == "join":
            digest = await session.scalar(select(Agent).where(Agent.user_id == user.id, Agent.name == "e2e-digest"))
            cloud = select(Connection.id).where(Connection.owner_id == user.id, Connection.name == LLMS[0])
            digest.connection_id = await session.scalar(cloud)
        else:
            await clean(session, user)
        if act == "seed":
            store()
            await seed(session, user, SecretBox(settings.encryption_key))
    await database.dispose()


asyncio.run(main(sys.argv[1]))
