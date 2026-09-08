"""SQLAlchemy models for thoughts · thinkings · thinking_steps · thought_stream
(docs/for-developers/modules/ask/spec.md).

``thoughts`` is the ask, written once and never edited. ``thinkings`` is one run
of a workflow over a thought (a rethink adds another row). ``thinking_steps`` is
one row **per attempt** of a task (docs/for-developers/modules/ask/features/when-it-cannot-answer.md) — the card's step
chips and
the trace are this table at two resolutions. ``thought_stream`` is the
append-only log Studio tails: persist first, then broadcast; every subscription
takes ``after=<seq>`` so a reload replays from the record (docs/for-developers/modules/ask/spec.md "a log with a
cursor").

Every JSON column is ``sqlalchemy.JSON`` (never JSONB) so SQLite dev keeps
working; ids are ``String(36)`` UUIDs like every other table.
"""

from __future__ import annotations

import enum
import uuid
from datetime import UTC, datetime

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from invana.modeller.models import Base


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _new_id() -> str:
    return str(uuid.uuid4())


class TriggeredBy(enum.StrEnum):
    """What opened this thinking (docs/for-developers/modules/agents/spec.md Q1's enum, +
    docs/for-developers/modules/work/spec.md's task trigger)."""

    user = "user"
    schedule = "schedule"
    # An assignment, or the last dependency closing. Either way the trace reads
    # the same, which is the point of using one trigger for both.
    task = "task"
    # A parent's `delegate` step (docs/for-developers/modules/work/spec.md).
    delegation = "delegation"


class ThinkingStatus(enum.StrEnum):
    queued = "queued"
    thinking = "thinking"
    awaiting_input = "awaiting_input"
    succeeded = "succeeded"
    failed = "failed"
    cancelled = "cancelled"


TERMINAL_THINKING_STATUSES = frozenset(
    {ThinkingStatus.succeeded, ThinkingStatus.failed, ThinkingStatus.cancelled, ThinkingStatus.awaiting_input}
)


class StepStatus(enum.StrEnum):
    queued = "queued"
    running = "running"
    needs_input = "needs_input"
    succeeded = "succeeded"
    failed = "failed"
    stopped = "stopped"


class Thought(Base):
    """The ask, as asked — immutable (docs/for-developers/modules/ask/spec.md)."""

    __tablename__ = "thoughts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_id)
    graph_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("graphs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # A thought attaches to a session's user message (docs/for-developers/modules/ask/spec.md); both nullable
    # so thoughts can later be posed outside a session (schedules, the CLI).
    session_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("sessions.id", ondelete="CASCADE"), nullable=True, index=True
    )
    message_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("session_messages.id", ondelete="SET NULL"), nullable=True
    )
    author_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    # An agent may pose a thought too (a delegation's brief), so the author is a
    # principal pair like every other actor column (docs/for-developers/modules/work/spec.md).
    author_kind: Mapped[str] = mapped_column(String(16), default="user", nullable=False)
    # The Task this thought is a pass at, when it is not a session ask. No FK —
    # a thought outlives the task's project moving around it.
    work_item_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    # "nl" | "ql" — how the ask was posed.
    kind: Mapped[str] = mapped_column(String(2), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    # The composer's knobs for this ask: language, llm_provider_id, timeout_s,
    # parameters — what a rethink needs to re-ask the same question.
    params: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class Thinking(Base):
    """One run of a workflow over a thought."""

    __tablename__ = "thinkings"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_id)
    thought_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("thoughts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    graph_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("graphs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # Which built-in workflow answers it. Derivable from the agent now, kept
    # because the trace of a pre-agent thinking still reads by it.
    workflow_key: Mapped[str] = mapped_column(String(64), nullable=False)
    # **The record of what actually ran** — never inferred from the session
    # (docs/for-developers/modules/agents/spec.md). A rethink under another agent records that agent here.
    agent_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    agent_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # The workflow *this* thinking runs, in the envelope grammar. Lives on the
    # thinking so the trace replays with the plan that actually ran, even after
    # the agent's envelope changes (R3).
    plan: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # Provenance: "template:<key>@<version>" · "generated" · "envelope" ·
    # "promoted:<key>" (docs/for-developers/modules/agents/spec.md V2).
    plan_source: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Bumped by each `plan.revised`; 0 until a plan lands.
    plan_version: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    triggered_by: Mapped[str] = mapped_column(String(16), default=TriggeredBy.user.value, nullable=False)
    # Delegation (docs/for-developers/modules/work/spec.md). The child is a full thinking — own plan, own
    # stream, own trace (R3); these two columns are the explicit chain
    # membership R5 demands, never inferred from timestamps.
    parent_thinking_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    delegated_by_step_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    task_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    # The human at the root of the chain, copied down to every child so a
    # delegated step never has to walk up the tree to attribute itself.
    on_behalf_of_user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    # Bounded by the envelope: rounds asked so far, replans spent so far.
    clarifications: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    replans: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    status: Mapped[str] = mapped_column(String(16), default=ThinkingStatus.queued.value, nullable=False)
    # The assistant reply this run writes when it finishes. A resume (docs/for-developers/modules/ask/spec.md
    # clarification) moves it to the new reply row; steps remember the reply
    # they ran under via ``ThinkingStep.message_id``.
    assistant_message_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("session_messages.id", ondelete="SET NULL"), nullable=True
    )
    queued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # Monotonic per-thinking emission counter — the stream's cursor.
    stream_seq: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    # Where to re-enter the workflow on resume: {"step": <index>}.
    cursor: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class ThinkingStep(Base):
    """One attempt of one task within a thinking."""

    __tablename__ = "thinking_steps"
    __table_args__ = (UniqueConstraint("thinking_id", "seq", "attempt", name="uq_thinking_step_attempt"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_id)
    thinking_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("thinkings.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # The assistant reply this attempt ran under, so a reply's step list is a
    # direct lookup and a resumed thinking's earlier question keeps its own.
    message_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("session_messages.id", ondelete="SET NULL"), nullable=True, index=True
    )
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    task_key: Mapped[str] = mapped_column(String(64), nullable=False)
    # The plan's own id for this step ("execute_a") — what a `${steps.X.y}`
    # binding refers to, and what the DAG labels its node.
    step_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # The resolved args this attempt ran with, envelope pins included.
    args: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # Human label from the workflow spec ("Understand"), docs/for-developers/modules/agents/spec.md
    label: Mapped[str] = mapped_column(String(64), nullable=False)
    attempt: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    status: Mapped[str] = mapped_column(String(16), default=StepStatus.queued.value, nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # The one-liner shown on the step row ("proposed Cypher · 5 lines").
    detail: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    # Trace: digests and small facts, never raw payloads (docs/for-developers/modules/ask/spec.md task contract).
    input: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    output: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    error: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    tokens_in: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tokens_out: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Two lists, two certainties (docs/for-developers/modules/work/spec.md). ``skills_offered`` is written
    # by prompt assembly and is a **fact**: this prose was in the prompt.
    # ``skills_applied`` comes back in the model's structured output and is a
    # **self-report** — the badge says *reported*, and nothing pretends
    # otherwise until skills are executable (§ 8.5).
    skills_offered: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    skills_applied: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    # Set by a `delegate` step: the child thinking this step waits on, so the
    # card can nest the child's rows under it.
    child_thinking_id: Mapped[str | None] = mapped_column(String(36), nullable=True)


class ThoughtStream(Base):
    """Append-only emission log for one thinking (docs/for-developers/modules/ask/spec.md "one structure, three
    jobs")."""

    __tablename__ = "thought_stream"
    __table_args__ = (UniqueConstraint("thinking_id", "seq", name="uq_thought_stream_seq"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_id)
    thinking_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("thinkings.id", ondelete="CASCADE"), nullable=False, index=True
    )
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(48), nullable=False)
    payload: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    # Lets a retried task's duplicate emission collapse (docs/for-developers/modules/ask/spec.md).
    idem_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
