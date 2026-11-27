"""Which LLMs are in use, for which roles, and the default LLM for each job.

An LLM is called only once an admin switches it on; switched on, it starts
allowed for every role. The switches live on the connection
(``connections.llm_access``: LLM id → ``{in_use, roles}``), read by the guard on
every ``generate``. Each job (answering questions, drafting models, explaining
queries) has at most one default per person, which must be an LLM in use::

    await set_llm_access(session, connection_id, {"qwen2.5:0.5b": LlmSwitch(in_use=True)})
    await set_default(session, person.id, Job.ASSISTANT, connection_id, "qwen2.5:0.5b")
"""

import uuid
from enum import StrEnum

from pydantic import BaseModel
from sqlalchemy import ForeignKey, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from invana.backend.access.roles import Role
from invana.backend.connectors.connections import Connection, get_connection
from invana.backend.core.db import Base, HasTimestamps
from invana.backend.core.errors import ValidationFailed


class Job(StrEnum):
    """What an LLM is picked to do by default."""

    ASSISTANT = "assistant"
    DRAFT_MODELS = "draft_models"
    EXPLAIN_QUERIES = "explain_queries"


class LlmDefault(HasTimestamps, Base):
    """One person's default LLM for one job."""

    __tablename__ = "llm_defaults"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    job: Mapped[str] = mapped_column(primary_key=True)  # a Job
    connection_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("connections.id", ondelete="CASCADE"))
    llm: Mapped[str]  # an LLM in use on that connection


class LlmSwitch(BaseModel):
    """Whether an LLM is in use, and the roles that may call it; switched on with no roles, every role."""

    in_use: bool
    roles: list[Role] | None = None


def in_use(connection: Connection, llm: str) -> bool:
    """Whether ``llm`` is switched on for ``connection``."""
    return bool((connection.llm_access or {}).get(llm, {}).get("in_use"))


async def set_llm_access(
    session: AsyncSession, connection_id: uuid.UUID, changes: dict[str, LlmSwitch | None]
) -> Connection:
    """Switch LLMs on or off and set their roles; ``None`` forgets one, and a default it held goes with it."""
    connection = await get_connection(session, connection_id)
    stored = dict(connection.llm_access or {})
    for llm, switch in changes.items():
        if switch is None:
            stored.pop(llm, None)
            continue
        roles = switch.roles if switch.roles is not None else stored.get(llm, {}).get("roles", list(Role))
        stored[llm] = {"in_use": switch.in_use, "roles": sorted({Role(r).value for r in roles})}
    connection.llm_access = stored or None
    stale = [llm for llm in changes if not stored.get(llm, {}).get("in_use")]
    if stale:
        for row in await session.scalars(
            select(LlmDefault).where(LlmDefault.connection_id == connection_id, LlmDefault.llm.in_(stale))
        ):
            await session.delete(row)
    return connection


async def list_defaults(session: AsyncSession, user_id: uuid.UUID) -> dict[Job, tuple[Connection, str] | None]:
    """Every job and the person's default: the connection and the LLM, or None."""
    rows = {row.job: row for row in await session.scalars(select(LlmDefault).where(LlmDefault.user_id == user_id))}
    found: dict[Job, tuple[Connection, str] | None] = {}
    for job in Job:
        row = rows.get(job.value)
        found[job] = (await get_connection(session, row.connection_id), row.llm) if row else None
    return found


async def set_default(
    session: AsyncSession, user_id: uuid.UUID, job: Job, connection_id: uuid.UUID | None, llm: str | None
) -> None:
    """Make ``llm`` on ``connection_id`` the person's default for ``job``, or clear it with ``None``; in use only."""
    row = await session.get(LlmDefault, (user_id, job.value))
    if connection_id is None or llm is None:
        if row is not None:
            await session.delete(row)
        return
    connection = await get_connection(session, connection_id)
    if not in_use(connection, llm):
        raise ValidationFailed(f"{llm} is not in use on {connection.name!r}; switch it on first.")
    row = row or LlmDefault(user_id=user_id, job=job.value)
    row.connection_id, row.llm = connection_id, llm
    session.add(row)


async def jobs_using(session: AsyncSession, user_id: uuid.UUID, connection_id: uuid.UUID) -> dict[str, list[Job]]:
    """The jobs each LLM of ``connection_id`` is the person's default for."""
    used: dict[str, list[Job]] = {}
    for row in await session.scalars(
        select(LlmDefault).where(LlmDefault.user_id == user_id, LlmDefault.connection_id == connection_id)
    ):
        used.setdefault(row.llm, []).append(Job(row.job))
    return used
