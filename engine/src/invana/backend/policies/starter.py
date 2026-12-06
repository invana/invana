"""The built-in policy **Metadata only**, and the attachments that make a fresh install answer its first question.

It is every built-in Assistant agent's job. A new LLM provider sees nothing until a cap is attached; the person
gives it one in Access (the starter is the usual first cap)::

    starter = await ensure_starter(session)
"""

import uuid

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.policies.models import STARTER, AccessPolicy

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
