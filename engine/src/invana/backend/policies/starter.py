"""The built-in policy **Metadata only**, and the attachments that make a fresh install answer its first question.

It is every built-in Assistant agent's job, and the cap of every LLM provider when it is added, so the first
question is answered from the models' names and kinds, never a value::

    starter = await ensure_starter(session)
    await attach_starter_cap(session, provider)   # on a new LLM provider
"""

import uuid

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.connectors.connections import Connection
from invana.backend.policies.models import STARTER, AccessPolicy, AttachedAs, PolicyAttachment

STARTER_NOTE = "Every model at Metadata only: names and kinds, never a value."


async def ensure_starter(session: AsyncSession) -> AccessPolicy:
    """The built-in policy, made when it is missing."""
    found = await session.scalar(select(AccessPolicy).where(AccessPolicy.builtin))
    if found is None:
        await session.execute(
            insert(AccessPolicy)
            .values(id=uuid.uuid7(), name=STARTER, note=STARTER_NOTE, builtin=True, version=1)
            .on_conflict_do_nothing()
        )
        found = await session.scalar(select(AccessPolicy).where(AccessPolicy.builtin))
    assert found is not None
    return found


async def attach_starter_cap(session: AsyncSession, provider: Connection) -> None:
    """Cap a new LLM provider with the built-in policy."""
    starter = await ensure_starter(session)
    session.add(PolicyAttachment(policy_id=starter.id, connection_id=provider.id, kind=AttachedAs.CAP))
    await session.flush()
