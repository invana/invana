"""What each person called over the last days, summed from ``usage_daily``.

The platform admin's Users list reads these figures: a count of calls, refusals, failures and tokens per
person, never a call's content::

    totals = await usage_by_user(session, [user.id], days=30)
    totals[user.id].calls  # 0 for a person who made none
"""

import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.access.record.recorder import UsageDaily


@dataclass(frozen=True)
class UserUsage:
    """One person's tool and LLM calls over ``days`` UTC days, today included."""

    days: int
    calls: int = 0
    refused: int = 0  # among calls: turned away before the call
    failed: int = 0  # among calls: the call ran and failed
    tokens_in: int = 0
    tokens_out: int = 0


async def usage_by_user(
    session: AsyncSession, user_ids: Iterable[uuid.UUID], *, days: int
) -> dict[uuid.UUID, UserUsage]:
    """Each of ``user_ids`` mapped to their usage over the last ``days`` UTC days; zeros when they made no call."""
    ids = list(user_ids)
    first = datetime.now(UTC).date() - timedelta(days=days - 1)
    rows = await session.execute(
        select(
            UsageDaily.user_id,
            func.sum(UsageDaily.calls),
            func.sum(UsageDaily.refused),
            func.sum(UsageDaily.failed),
            func.sum(UsageDaily.tokens_in),
            func.sum(UsageDaily.tokens_out),
        )
        .where(UsageDaily.user_id.in_(ids), UsageDaily.day >= first)
        .group_by(UsageDaily.user_id)
    )
    found = {
        user_id: UserUsage(days, int(calls), int(refused), int(failed), int(tokens_in), int(tokens_out))
        for user_id, calls, refused, failed, tokens_in, tokens_out in rows
    }
    return {user_id: found.get(user_id, UserUsage(days)) for user_id in ids}
