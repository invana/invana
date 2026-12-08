"""``propose``: the one tool that changes anything, by saving the steps the LLM suggests as a proposal.

It is offered to an agent holding a skill with proposal kinds, and its ``kind`` lists only those kinds (a model kind
only on a session in a Graph). Each step names a kind; its ``args`` are read as the kind reads them, and a step that
does not fit, or a kind the agent does not hold, refuses the whole ``propose`` so the LLM writes it again. The kinds
that share a check are checked together, in the order their kinds registered (a load after the publish it waits
for); a step that would not fit what it changes is kept with its issues, so the person sees why. A step on the
proposing agent itself or its job is refused ``access.self``, a refused step of the run. Nothing changes until the
person accepts a step::

    result = await call(run, "propose", {"summary": "Add iata", "steps": [
        {"kind": "property.add", "model": "AirRoutes", "type": "airport", "args": {"name": "iata"}},
    ]})
    result.blocks   # the proposal block the person accepts or rejects each step in
"""

import uuid
from typing import Any

from pydantic import BaseModel, ConfigDict, ValidationError

from invana.backend.ai.proposals import (
    Proposal,
    ProposalOut,
    ProposalStep,
    Proposing,
    StepIn,
    Written,
    block,
    proposal_out,
    step_refused,
)
from invana.backend.ai.tools.registry import (
    KINDS,
    Check,
    Text,
    ToolResult,
    ToolRun,
    as_json,
    graph_of,
    tool,
)
from invana.backend.core.errors import NotFound, ValidationFailed


def kinds_of(run: ToolRun) -> list[str]:
    """The kinds ``run`` may propose: its skills' kinds, a model kind only on a session in a Graph."""
    return [k.name for k in KINDS.values() if k.skill.name in run.skills and (run.graph_id or not k.graph)]


def _narrow(run: ToolRun, schema: dict[str, Any]) -> dict[str, Any] | None:
    """``propose`` with its ``kind`` listing ``run``'s kinds and ``args`` what each holds; not offered without one."""
    kinds = kinds_of(run)
    if not kinds:
        return None
    step = schema["properties"]["steps"]["items"]["properties"]
    step["kind"]["enum"] = kinds
    step["args"]["description"] = "What the step sets, by kind: " + "; ".join(f"{k} {KINDS[k].hint}" for k in kinds)
    return schema


class ProposedStep(BaseModel):  # one change: its kind, what it is on, what it sets
    model_config = ConfigDict(extra="allow")

    kind: Text
    model: Text | None = None
    type: Text | None = None
    property: Text | None = None
    policy: Text | None = None
    agent: Text | None = None
    args: dict[str, Any] | None = None


class Propose(BaseModel):
    summary: Text
    steps: list[ProposedStep]


def _parse(raw: dict[str, Any], i: int, kinds: list[str]) -> Written:
    """The ``i``-th step as the LLM wrote it, with its ``args`` read as its kind reads them."""
    try:
        step = StepIn.model_validate(raw)
        if step.kind not in kinds:
            raise ValidationFailed(
                f"Step {i}: {step.kind} is not a kind you may propose; yours are {', '.join(kinds)}."
            )
        args = KINDS[step.kind].args
        return Written(i, step, args.model_validate(step.args) if args else None)
    except ValidationError as error:
        raise step_refused(i, error) from None


async def propose(
    p: Proposing, session_id: uuid.UUID, turn_id: uuid.UUID, summary: str, steps: list[dict[str, Any]], kinds: list[str]
) -> ProposalOut:
    """Check ``steps``, each of ``kinds``, by their kinds and save them as a proposal of the session's turn: in
    ``p.graph`` when a step changes a model, otherwise on no Graph."""
    if not steps:
        raise ValidationFailed("A proposal needs at least one step.")
    written = [_parse(raw, i, kinds) for i, raw in enumerate(steps, 1)]
    checks: dict[Check, list[Written]] = {}
    for w in written:
        checks.setdefault(KINDS[w.step.kind].check, []).append(w)
    order = {name: i for i, name in enumerate(KINDS)}  # a check that reads earlier kinds' steps runs after them
    for check, together in sorted(checks.items(), key=lambda c: min(order[w.step.kind] for w in c[1])):
        await check(p, together)
    graph_id = p.graph.id if p.graph is not None and any(KINDS[w.step.kind].graph for w in written) else None
    proposal = Proposal(session_id=session_id, turn_id=turn_id, graph_id=graph_id, summary=summary or "Changes")
    p.session.add(proposal)
    await p.session.flush()
    for n, plan in enumerate(p.planned, 1):
        base = {"issues": plan.issues, "after": sorted(plan.after)} | plan.base
        p.session.add(
            ProposalStep(proposal_id=proposal.id, n=n, kind=plan.kind, target=plan.target, args=plan.args, base=base)
        )
    await p.session.flush()
    await p.session.refresh(proposal)
    return await proposal_out(p.session, proposal)


async def _not_hidden(run: ToolRun, graph: str, steps: list[dict[str, Any]]) -> None:
    """Refuse a proposal on a model the LLM may not know is there as not found, as the read tools do, and record it
    as hidden: a step's ``model``, or a stitch's ends."""
    for step in steps:
        ends = (step.get("args") or {}) if step.get("kind") == "stitch.declare" else {}
        for name in filter(None, [step.get("model"), ends.get("from_model"), ends.get("to_model")]):
            if isinstance(name, str) and not run.sees_model(name):
                await run.hide("propose", name)
                raise NotFound(f"{graph} has no model {name!r}.")


@tool(
    "propose",
    None,
    "Propose changes as steps; nothing changes until the person accepts a step. Name models, types and properties as "
    "read_model shows them, policies and agents as list_policies and list_agents do; args holds what a step sets.",
    writes=True,
    narrow=_narrow,
)
async def propose_changes(run: ToolRun, args: Propose) -> ToolResult:
    """Save the changes the LLM suggests as a proposal the person accepts or rejects; nothing changes yet."""
    if run.session_id is None or run.turn_id is None:
        raise ValidationFailed("propose runs only inside a turn.")
    steps = [s.model_dump(exclude_none=True) for s in args.steps]
    async with run.database.session() as session:  # a ``SelfTarget`` refusal is the call's step, settled by call()
        graph = await graph_of(session, run) if run.graph_id is not None else None
        if graph is not None:
            await _not_hidden(run, graph.name, steps)
        proposing = Proposing(
            session, run.principal, graph, run.agent_id, pool=run.pool, settings=run.settings, record=run.record
        )
        proposal = await propose(proposing, run.session_id, run.turn_id, args.summary, steps, kinds_of(run))
    shown = [{"n": s.n, "kind": s.kind, "target": s.target, "issues": s.issues} for s in proposal.steps]
    return ToolResult(
        as_json({"proposal": str(proposal.id), "steps": shown, "the_person_accepts_or_rejects_each_step": True}),
        [block(proposal)],
        result=f"{len(shown)} {'step' if len(shown) == 1 else 'steps'}",
    )
