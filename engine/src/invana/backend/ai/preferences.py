"""A person's assistant preferences over the install's defaults, and the retention sweep that reads them.

One row per person, made on their first save; a null column is the install default. ``keep_days`` is how long
a session is kept after its last turn: ``-1`` for ever, else ``MIN_KEEP_DAYS`` to ``MAX_KEEP_DAYS``.
``max_tokens`` and ``max_steps`` bound each of the person's turns. The sweep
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
from invana.backend.ai.sessions import Session, Turn, TurnState, clear_text, held
from invana.backend.core.config import Settings
from invana.backend.core.db import Base, HasTimestamps, utcnow
from invana.backend.core.errors import ValidationFailed

FOREVER = -1
MIN_KEEP_DAYS = 7
MAX_KEEP_DAYS = 3_650
TOKENS_RANGE = (256, 32_000)
STEPS_RANGE = (1, 40)


class AssistantPreferences(HasTimestamps, Base):
    """One person's overrides of the install's assistant defaults; null is the default."""

    __tablename__ = "assistant_preferences"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    keep_days: Mapped[int | None]  # days a session is kept after its last turn; -1 for ever
    max_tokens: Mapped[int | None]  # the most one converse may write
    max_steps: Mapped[int | None]  # the most tool calls in one turn


class Preference(BaseModel):
    """One preference as a turn or the sweep reads it, with what Studio needs to draw it."""

    value: int  # what is used: the person's, else the install's
    default: int  # the install's
    min: int
    max: int
    overridden: bool  # the person has set their own


class PreferencesOut(BaseModel):
    """A person's preferences."""

    max_tokens: Preference
    max_steps: Preference
    keep_days: Preference


class PreferencesIn(BaseModel):
    """What a person changes: a number sets, null goes back to the install default, a key left out stays."""

    max_tokens: int | None = None
    max_steps: int | None = None
    keep_days: int | None = None


def _preference(mine: int | None, default: int, low: int, high: int) -> Preference:
    return Preference(
        value=default if mine is None else mine, default=default, min=low, max=high, overridden=mine is not None
    )


def _out(row: AssistantPreferences | None, settings: Settings) -> PreferencesOut:
    return PreferencesOut(
        max_tokens=_preference(row.max_tokens if row else None, settings.assistant_max_tokens, *TOKENS_RANGE),
        max_steps=_preference(row.max_steps if row else None, settings.assistant_max_steps, *STEPS_RANGE),
        keep_days=_preference(
            row.keep_days if row else None, settings.assistant_keep_days, MIN_KEEP_DAYS, MAX_KEEP_DAYS
        ),
    )


async def turn_limits(session: AsyncSession, user_id: uuid.UUID, settings: Settings) -> tuple[int, int]:
    """``(max_tokens, max_steps)`` a person's turn uses: their own, else the install's."""
    row = await session.get(AssistantPreferences, user_id)
    out = _out(row, settings)
    return out.max_tokens.value, out.max_steps.value


async def get_preferences(session: AsyncSession, principal: Principal, settings: Settings) -> PreferencesOut:
    """The person's preferences; the install's defaults until they change one."""
    return _out(await session.get(AssistantPreferences, principal.user_id), settings)


async def set_preferences(
    session: AsyncSession, principal: Principal, settings: Settings, change: PreferencesIn
) -> PreferencesOut:
    """Save the person's preferences; a number in its range sets, null goes back to the install default.

    A value out of its range is ``ValidationFailed`` and nothing is saved. ``keep_days`` is also ``-1`` for ever.
    """
    values = {key: getattr(change, key) for key in change.model_fields_set}
    for key, low, high in (("max_tokens", *TOKENS_RANGE), ("max_steps", *STEPS_RANGE)):
        if values.get(key) is not None and not low <= values[key] <= high:
            raise ValidationFailed(f"{key} is {low} to {high}.")
    days = values.get("keep_days")
    if days is not None and days != FOREVER and not MIN_KEEP_DAYS <= days <= MAX_KEEP_DAYS:
        raise ValidationFailed(f"keep_days is {FOREVER} (for ever) or {MIN_KEEP_DAYS} to {MAX_KEEP_DAYS} days.")
    row = await session.get(AssistantPreferences, principal.user_id)
    if values and row is None:
        row = AssistantPreferences(user_id=principal.user_id)
        session.add(row)
    for key, value in values.items():
        setattr(row, key, value)
    return _out(row, settings)


async def delete_expired(session: AsyncSession, settings: Settings) -> int:
    """Delete every session past its person's ``keep_days``, and say how many went.

    A session is as old as its last turn (its own timestamp when it has none). One with a turn running or a
    step still open is left; so is every session of a person who keeps them for ever. A board's conversation is never
    removed: past its keep days it loses its text and stays.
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
    ids = list(await session.scalars(expired.where(~held())))
    if ids:
        await session.execute(delete(Session).where(Session.id.in_(ids)))
    kept = list(await session.scalars(expired.where(held())))  # a board's, or one a fork reads: its text only
    if kept:
        await clear_text(session, kept)
    return len(ids)
