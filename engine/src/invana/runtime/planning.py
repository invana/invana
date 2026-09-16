"""Turning an agent's envelope into the rows a thinking runs (docs/for-developers/modules/agents/spec.md).

Two modes, one function. docs/for-developers/modules/agents/spec.md ships both and makes the mode **the
agent's**, not the ask's — the envelope's ``entry`` says whether this agent
plans, which is what keeps "two agents thinking the same thought differently"
meaningful.

| Mode | Envelope | What is queued at open |
|---|---|---|
| **M1 static** | ``entry`` is a task, ``steps`` are given | every step, before the
  first LLM call — docs/for-developers/modules/ask/features/streaming-and-the-workflow.md unchanged |
| **M3 plan-first** | ``entry`` is ``understand`` / ``plan`` | *Understand* and
  *Plan* only; the rest appear when ``plan.proposed`` lands |

A static agent is the degenerate case of a planning one, which is the sign the
abstraction is right (docs/for-developers/modules/ask/spec.md's phrasing, one level up).
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from invana.apps.agents.envelope import Envelope, PlanRejected, PlanStep, apply_pins, validate_plan
from invana.apps.agents.models import Agent
from invana.apps.agents.registry import LABELS, Template, template_for
from invana.runtime.catalogue import CATALOGUE
from invana.runtime.models import StepStatus, Thinking, ThinkingStep

# The two rows a planning agent always starts with. `understand_intent` is
# skipped for a QL ask — there is nothing to understand about a query the user
# typed, and pretending otherwise costs an LLM call for a certain answer.
UNDERSTAND_STEP = PlanStep(id="understand", task="understand_intent", label=LABELS["understand_intent"])
PLAN_STEP = PlanStep(id="plan", task="plan_workflow", label=LABELS["plan_workflow"])


@dataclass(frozen=True, slots=True)
class Opening:
    """What to write when a thinking opens."""

    steps: tuple[PlanStep, ...]
    envelope: Envelope
    plans: bool


def opening_for(agent: Agent, *, ask_kind: str) -> Opening:
    envelope = Envelope.from_spec(agent.workflow_spec, budget=agent.effective_budget)
    if not envelope.plans:
        return Opening(steps=envelope.steps, envelope=envelope, plans=False)
    head = (PLAN_STEP,) if ask_kind == "ql" else (UNDERSTAND_STEP, PLAN_STEP)
    return Opening(steps=head, envelope=envelope, plans=True)


def select_template(*, envelope: Envelope, ask_kind: str, intent_kind: str) -> Template | None:
    """The template a Plan step picks — **no LLM call in the common case**.

    A template the envelope does not list is not selected even if the intent map
    points at it: the envelope permits, the map suggests, the Plan step selects
    (docs/for-developers/modules/agents/spec.md).
    """
    template = template_for(ask_kind=ask_kind, intent_kind=intent_kind)
    if template is None:
        return None
    if envelope.templates and template.key not in envelope.templates:
        return None
    return template


def resolve_plan(
    *,
    envelope: Envelope,
    raw_steps: list[dict],
    source: str,
) -> tuple[list[PlanStep], str]:
    """Validate a proposed plan and overlay the envelope's pins.

    Raises :class:`~invana.apps.agents.envelope.PlanRejected`, which the runtime
    turns into a failure of the *planning* step — so a bad plan fails at step 2
    with a reason, never at step 6 with a surprise.

    **This is where the catalogue crosses the band.** The validator is band 2
    and the declaration is band 3, so the runtime hands its own catalogue down
    rather than the envelope reaching up for it.
    """
    validated = validate_plan(raw_steps, envelope, catalogue=CATALOGUE)
    return apply_pins(validated, envelope), source


async def queue_plan_steps(
    db: AsyncSession,
    *,
    thinking: Thinking,
    message_id: str | None,
    steps: list[PlanStep],
    start_seq: int,
) -> list[ThinkingStep]:
    """Write the queued rows for a landed plan.

    Called when ``plan.proposed`` is emitted, so a subscriber sees the whole
    remaining shape at once — the "this is what I'm about to do" moment that
    distinguishes plan-first from step-wise planning.
    """
    rows: list[ThinkingStep] = []
    for offset, step in enumerate(steps):
        row = ThinkingStep(
            thinking_id=thinking.id,
            message_id=message_id,
            seq=start_seq + offset,
            step_id=step.id,
            task_key=step.task,
            label=step.label,
            args=step.args or None,
            attempt=1,
            status=StepStatus.queued.value,
        )
        db.add(row)
        rows.append(row)
    await db.flush()
    return rows


def plan_payload(steps: list[PlanStep], *, source: str, version: int) -> dict:
    """The ``plan.proposed`` / ``plan.revised`` emission, and what lands in
    ``thinkings.plan`` — the same document, so the trace replays what ran."""
    return {
        "version": version,
        "source": source,
        "steps": [s.as_dict() for s in steps],
    }


__all__ = [
    "PLAN_STEP",
    "UNDERSTAND_STEP",
    "Opening",
    "PlanRejected",
    "opening_for",
    "plan_payload",
    "queue_plan_steps",
    "resolve_plan",
    "select_template",
]
