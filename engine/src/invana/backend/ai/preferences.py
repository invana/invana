"""A person's assistant preferences over the install's defaults, and the retention sweep that reads them.

One row per person, made on their first save; a null column is the install default. ``keep_days`` is how long
a session is kept after its last turn: ``-1`` for ever, else ``MIN_KEEP_DAYS`` to ``MAX_KEEP_DAYS``. The sweep
deletes each person's sessions past it, with their turns and proposals (cascades), and leaves a session with a
turn running or a step still open::

    mine = await get_preferences(session, principal, settings)       # keep_days.value == 90 until changed
    await set_preferences(session, principal, settings, PreferencesIn(keep_days=30))
    deleted = await delete_expired(session, settings)                 # how many sessions went
"""

import uuid

from pydantic import BaseModel
from sqlalchemy import ForeignKey, delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from invana.backend.access.identity.models import Principal
from invana.backend.ai.proposals import Proposal, ProposalStep, StepState
from invana.backend.ai.sessions import Session, Turn, TurnState
from invana.backend.core.config import Settings
from invana.backend.core.db import Base, HasTimestamps, utcnow
from invana.backend.core.errors import ValidationFailed

FOREVER = -1
MIN_KEEP_DAYS = 7
MAX_KEEP_DAYS = 3_650


class AssistantPreferences(HasTimestamps, Base):
    """One person's overrides of the install's assistant defaults; null is the default."""

    __tablename__ = "assistant_preferences"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    keep_days: Mapped[int | None]  # days a session is kept after its last turn; -1 for ever


class Preference(BaseModel):
    """One preference as a turn or the sweep reads it, with what Studio needs to draw it."""

    value: int  # what is used: the person's, else the install's
    default: int  # the install's
    min: int
    max: int
    overridden: bool  # the person has set their own


class PreferencesOut(BaseModel):
    """A person's preferences."""

    keep_days: Preference


class PreferencesIn(BaseModel):
    """What a person changes: a number sets, null goes back to the install default, a key left out stays."""

    keep_days: int | None = None


def _keep_days(row: AssistantPreferences | None, settings: Settings) -> Preference:
    mine = row.keep_days if row else None
    return Preference(
        value=settings.assistant_keep_days if mine is None else mine,
        default=settings.assistant_keep_days,
        min=MIN_KEEP_DAYS,
        max=MAX_KEEP_DAYS,
        overridden=mine is not None,
    )


async def get_preferences(session: AsyncSession, principal: Principal, settings: Settings) -> PreferencesOut:
    """The person's preferences; the install's defaults until they change one."""
    return PreferencesOut(keep_days=_keep_days(await session.get(AssistantPreferences, principal.user_id), settings))


async def set_preferences(
    session: AsyncSession, principal: Principal, settings: Settings, change: PreferencesIn
) -> PreferencesOut:
    """Save the person's preferences; ``keep_days`` is ``-1`` or 7 to 3,650 days, null for the install default."""
    row = await session.get(AssistantPreferences, principal.user_id)
    if "keep_days" in change.model_fields_set:
        days = change.keep_days
        if days is not None and days != FOREVER and not MIN_KEEP_DAYS <= days <= MAX_KEEP_DAYS:
            raise ValidationFailed(f"keep_days is {FOREVER} (for ever) or {MIN_KEEP_DAYS} to {MAX_KEEP_DAYS} days.")
        if row is None:
            row = AssistantPreferences(user_id=principal.user_id)
            session.add(row)
        row.keep_days = days
    return PreferencesOut(keep_days=_keep_days(row, settings))


async def delete_expired(session: AsyncSession, settings: Settings) -> int:
    """Delete every session past its person's ``keep_days``, and say how many went.

    A session is as old as its last turn (its own timestamp when it has none). One with a turn running or a
    step still open is left; so is every session of a person who keeps them for ever.
    """
    last = func.coalesce(
        select(func.max(Turn.created_at)).where(Turn.session_id == Session.id).scalar_subquery(), Session.created_at
    )
    keep = func.coalesce(AssistantPreferences.keep_days, settings.assistant_keep_days)
    running = select(Turn.id).where(Turn.session_id == Session.id, Turn.state == TurnState.RUNNING).exists()
    waiting = (
        select(ProposalStep.id)
        .join(Proposal, ProposalStep.proposal_id == Proposal.id)
        .where(Proposal.session_id == Session.id, ProposalStep.state == StepState.OPEN)
        .exists()
    )
    expired = (
        select(Session.id)
        .outerjoin(AssistantPreferences, AssistantPreferences.user_id == Session.user_id)
        .where(keep != FOREVER, last < utcnow() - func.make_interval(0, 0, 0, keep), ~running, ~waiting)
    )
    ids = list(await session.scalars(expired))
    if ids:
        await session.execute(delete(Session).where(Session.id.in_(ids)))
    return len(ids)
