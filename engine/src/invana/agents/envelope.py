"""The envelope, and the validator that keeps a planned workflow inside it.

docs/for-developers/modules/ask/spec.md **D2** rejected workflow-as-code because a spec drives dispatch. A plan
the *model* writes is authored too — by the model — so it stays safe the same
way D2's ``plan`` task does: **the model proposes, the interpreter disposes**
(docs/for-developers/modules/agents/spec.md).

Two documents, one grammar:

``Envelope``
    ``agents.workflow_spec`` — set by the agent's author. Names the tasks any
    plan may contain (``allow``), the args no plan may rebind (``pins``), the
    preconditions a plan must honour (``require``), the library workflows a
    *Plan* step may select (``templates``), and the budget ceilings.

``Plan``
    ``thinkings.plan`` — written per ask by the *Plan* step, either by matching
    a template (no LLM) or by generating one. Validated against the envelope
    **before dispatch**, never at step 6.

The grammar is inert data on purpose: ``${steps.X.y}`` is a path lookup, not an
expression, so there is nowhere for a model to put code (docs/for-developers/modules/agents/spec.md).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

# ``${steps.<step_id>.<path.to.value>}`` — the whole binding grammar.
_BINDING = re.compile(r"^\$\{steps\.([A-Za-z0-9_]+)\.([A-Za-z0-9_.]+)\}$")

# Steps whose task is `execute_graph_query` must be preceded by a validation.
# Expressed as data so an envelope can add its own without touching this file.
DEFAULT_REQUIRE: tuple[dict[str, str], ...] = ({"task": "execute_graph_query", "after": "validate_query"},)


class PlanRejected(Exception):
    """A plan failed validation against its envelope.

    Raised by :func:`validate_plan` and turned into a step failure of the
    *planning* step by the runtime, with the one-repair policy applied — the
    same posture taken in docs/for-developers/modules/ask/features/when-it-cannot-answer.md for an invalid generated
    query, one level up.
    """

    def __init__(self, errors: list[str]) -> None:
        super().__init__("; ".join(errors))
        self.errors = errors


@dataclass(frozen=True, slots=True)
class PlanStep:
    """One step of a plan, in the § 3.1 shape."""

    id: str
    task: str
    label: str
    args: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def parse(cls, raw: Any, *, index: int) -> PlanStep:
        if not isinstance(raw, dict):
            raise PlanRejected([f"step {index}: not an object"])
        task = raw.get("task") or raw.get("task_key")
        if not isinstance(task, str) or not task:
            raise PlanRejected([f"step {index}: missing 'task'"])
        label = raw.get("label")
        if not isinstance(label, str) or not label:
            # A step with no label has no row on the card — the plan would run
            # invisibly, which is the one thing promise #3 does not allow.
            raise PlanRejected([f"step {index} ({task}): missing 'label'"])
        args = raw.get("args") or {}
        if not isinstance(args, dict):
            raise PlanRejected([f"step {index} ({task}): 'args' is not an object"])
        return cls(id=str(raw.get("id") or f"{task}_{index}"), task=task, label=label, args=args)

    def as_dict(self) -> dict:
        return {"id": self.id, "task": self.task, "label": self.label, "args": self.args}


@dataclass(frozen=True, slots=True)
class Envelope:
    """What any plan under this agent may contain."""

    allow: frozenset[str]
    # Args the envelope fixes. A plan may not rebind these — ``read_only: true``
    # on ``execute_graph_query`` is the one that matters, and it is why a data
    # canvas can never be written from Studio.
    pins: dict[str, dict[str, Any]]
    require: tuple[dict[str, str], ...]
    templates: frozenset[str]
    # Where the agent starts. ``understand`` / ``plan`` mean it plans (M3);
    # anything else means the envelope's own ``steps`` are the plan (M1).
    entry: str | None
    steps: tuple[PlanStep, ...]
    max_steps: int
    max_replans: int
    max_clarifications: int

    @classmethod
    def from_spec(cls, spec: dict | None, *, budget: dict | None = None) -> Envelope:
        spec = spec or {}
        budget = budget or {}
        raw_steps = spec.get("steps") or []
        steps = tuple(PlanStep.parse(s, index=i) for i, s in enumerate(raw_steps))
        pins = {k: v for k, v in (spec.get("pins") or {}).items() if isinstance(v, dict)}
        require = tuple(
            r for r in (spec.get("require") or DEFAULT_REQUIRE) if isinstance(r, dict) and "task" in r and "after" in r
        )
        # An envelope with static steps but no explicit allow-list allows
        # exactly what it declares — the degenerate case named in docs/for-developers/modules/agents/spec.md.
        allow = spec.get("allow")
        allow_set = frozenset(allow) if allow else frozenset(s.task for s in steps)
        return cls(
            allow=allow_set,
            pins=pins,
            require=require,
            templates=frozenset(spec.get("templates") or []),
            entry=spec.get("entry"),
            steps=steps,
            max_steps=int(spec.get("max_steps") or budget.get("max_steps") or 24),
            max_replans=int(spec.get("max_replans") or budget.get("max_replans") or 1),
            max_clarifications=int(spec.get("max_clarifications") or budget.get("max_clarifications") or 3),
        )

    @property
    def plans(self) -> bool:
        """Whether this agent composes its plan per ask (M3) or is static (M1)."""
        return self.entry in {"understand", "plan"}

    def pinned_args(self, task: str) -> dict[str, Any]:
        return dict(self.pins.get(task) or {})


def validate_plan(plan_steps: list[Any], envelope: Envelope) -> list[PlanStep]:
    """Check a proposed plan against the envelope. Raises :class:`PlanRejected`.

    Every check tabulated in docs/for-developers/modules/agents/spec.md, run at dispatch rather than at save
    time — the validator is the same one because the grammar is the same.
    Errors accumulate so the model gets the whole list back on its one repair,
    not the first problem over and over.
    """
    errors: list[str] = []

    if not plan_steps:
        raise PlanRejected(["the plan has no steps"])
    if len(plan_steps) > envelope.max_steps:
        # Rejected, never truncated: half a plan answers a different question.
        raise PlanRejected([f"the plan has {len(plan_steps)} steps; the envelope allows {envelope.max_steps}"])

    steps = [PlanStep.parse(s, index=i) for i, s in enumerate(plan_steps)]

    seen: set[str] = set()
    for i, step in enumerate(steps):
        if step.task not in envelope.allow:
            errors.append(f"step {i} '{step.id}': task '{step.task}' is not in the envelope's allow-list")
        if step.id in seen:
            errors.append(f"step {i}: duplicate step id '{step.id}'")
        seen.add(step.id)

        pinned = envelope.pinned_args(step.task)
        for key, value in pinned.items():
            if key in step.args and step.args[key] != value:
                errors.append(
                    f"step {i} '{step.id}': '{key}' is pinned to {value!r} by the envelope and cannot be rebound"
                )

        for key, value in step.args.items():
            if not isinstance(value, str):
                continue
            match = _BINDING.match(value)
            if match is None:
                if value.startswith("${"):
                    errors.append(f"step {i} '{step.id}': '{key}' is not a valid ${{steps.X.y}} binding")
                continue
            ref = match.group(1)
            if ref == step.id:
                errors.append(f"step {i} '{step.id}': '{key}' binds to itself")
            elif ref not in seen:
                # `seen` holds only the steps *before* this one, so this catches
                # both forward references and references to nothing.
                errors.append(f"step {i} '{step.id}': '{key}' binds to '{ref}', which does not run before it")

    for rule in envelope.require:
        task, after = rule["task"], rule["after"]
        satisfied_at: int | None = None
        for i, step in enumerate(steps):
            if step.task == after:
                satisfied_at = i
            elif step.task == task and satisfied_at is None:
                errors.append(f"step {i} '{step.id}': '{task}' requires '{after}' to run before it")
                break

    if errors:
        raise PlanRejected(errors)
    return steps


def apply_pins(steps: list[PlanStep], envelope: Envelope) -> list[PlanStep]:
    """Overlay the envelope's pinned args onto a validated plan.

    Validation guarantees no step *contradicts* a pin; this adds the ones the
    plan simply left out, so ``read_only: true`` holds even for a plan that
    never mentioned it.
    """
    return [
        PlanStep(id=s.id, task=s.task, label=s.label, args={**s.args, **envelope.pinned_args(s.task)}) for s in steps
    ]
