"""Assistant proposals: the changes one answer suggests, each a step a person accepts or rejects.

``propose`` checks every step against the draft as it would be on accept (each step
seeing the ones before it) and saves them; it changes no model. Each step keeps what
it changes (``target``), what it sets (``args``) and what it was proposed against
(``base``: the draft's id, the type keys it reads, the steps it needs, the issues
found then)::

    proposal = await propose(session, graph, session_id, turn_id, "Add iata to airport", [
        {"kind": "property.add", "model": "AirRoutes", "type": "airport", "args": {"name": "iata"}},
    ])

Accepting a step checks it again and applies it as the person, through the function
that does it by hand; a draft is started when the model has none. A step that no
longer fits (the draft was published or discarded, a type is gone, the store refuses
it) turns ``stale`` and nothing is applied::

    out = await accept_step(ctx, proposal.id, 1)       # needs a modeller; stale → ProposalStale
    out = await reject_step(ctx, proposal.id, 2)
    out = await accept_all(ctx, proposal.id)           # in order; stops at the first stale step
"""

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, ConfigDict, ValidationError
from sqlalchemy import Enum, ForeignKey, UniqueConstraint, select, update
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from invana.backend.ai.errors import ProposalStale
from invana.backend.ai.sessions import Session
from invana.backend.core.db import Base, HasCreatedAt, HasId
from invana.backend.core.errors import Conflict, NotFound, PermissionDenied, ValidationFailed
from invana.backend.graphdata.run import Acting, guarded_graph
from invana.backend.graphs.graphs import Graph
from invana.backend.ontology.models.base import Content, EdgeTypeShape, Model, NodeTypeShape, Property
from invana.backend.ontology.models.store import (
    EdgeTypeIn,
    EdgeTypePatch,
    NodeTypeIn,
    NodeTypePatch,
    active_version,
    actives,
    add_edge_type,
    add_node_type,
    draft_version,
    get_model,
    remove_edge_type,
    remove_node_type,
    start_draft,
    update_edge_type,
    update_node_type,
    version_content,
)
from invana.backend.ontology.models.validate import validate_content
from invana.backend.ontology.stitches import StitchIn, StitchKind, declare_stitch

if TYPE_CHECKING:
    from invana.backend.ai.runtime import Context


def _enum(kind: type[StrEnum], name: str) -> Enum:
    return Enum(kind, name=name, values_callable=lambda e: [m.value for m in e])


class StepState(StrEnum):
    """Where a step is."""

    OPEN = "open"
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    STALE = "stale"  # no longer fits what it was proposed against; nothing applied


class Proposal(HasId, HasCreatedAt, Base):
    """The changes one answer suggests."""

    __tablename__ = "assistant_proposals"

    session_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("assistant_sessions.id", ondelete="CASCADE"), index=True)
    turn_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("assistant_turns.id", ondelete="CASCADE"))
    graph_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("graphs.id", ondelete="CASCADE"))
    summary: Mapped[str]  # one line


class ProposalStep(HasId, Base):
    """One change in a proposal."""

    __tablename__ = "assistant_steps"
    __table_args__ = (UniqueConstraint("proposal_id", "n"),)

    proposal_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("assistant_proposals.id", ondelete="CASCADE"))
    n: Mapped[int]  # order in its proposal
    kind: Mapped[str]  # node_type.add, property.add, stitch.declare, …
    target: Mapped[dict[str, Any]] = mapped_column(JSONB)  # the model, type key or stitch ends it changes
    args: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)  # what it sets
    base: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)  # draft id, type keys, steps needed, issues
    state: Mapped[StepState] = mapped_column(_enum(StepState, "assistant_step_state"), default=StepState.OPEN)
    reason: Mapped[str | None]  # why stale or refused
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB)  # what accepting made: a draft version, a stitch id
    decided_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    decided_at: Mapped[datetime | None]


# ── shapes ──────────────────────────────────────────────────────────────────

StepKind = Literal[
    "node_type.add",
    "node_type.change",
    "node_type.remove",
    "edge_type.add",
    "edge_type.change",
    "edge_type.remove",
    "property.add",
    "property.change",
    "property.remove",
    "stitch.declare",
]
KIND_NAMES: tuple[str, ...] = StepKind.__args__  # type: ignore[attr-defined]

ARGS: dict[str, type[BaseModel]] = {
    "node_type.add": NodeTypeIn,
    "node_type.change": NodeTypePatch,
    "edge_type.add": EdgeTypeIn,
    "edge_type.change": EdgeTypePatch,
    "property.add": Property,
    "stitch.declare": StitchIn,
}


class StepIn(BaseModel):
    """One change as the LLM writes it: its kind, where by name, and what it sets."""

    model_config = ConfigDict(extra="forbid")

    kind: StepKind
    model: str | None = None  # every kind but stitch.declare
    type: str | None = None  # the node or edge type changed; for property.* the type that holds it
    property: str | None = None  # property.change and .remove
    args: dict[str, Any] = {}


class StepOut(BaseModel):
    """One step, as the person reads it."""

    n: int
    kind: str
    target: dict[str, Any]
    args: dict[str, Any]
    issues: list[str]  # found when proposed
    after: list[int]  # steps it needs accepted first
    state: StepState
    reason: str | None
    result: dict[str, Any] | None
    decided_by: uuid.UUID | None
    decided_at: datetime | None


class ProposalOut(BaseModel):
    """A proposal and its steps, in order."""

    id: uuid.UUID
    session_id: uuid.UUID
    turn_id: uuid.UUID
    summary: str
    created_at: datetime
    steps: list[StepOut]


def _step_out(step: ProposalStep) -> StepOut:
    return StepOut(
        n=step.n,
        kind=step.kind,
        target=step.target,
        args=step.args,
        issues=step.base.get("issues", []),
        after=step.base.get("after", []),
        state=step.state,
        reason=step.reason,
        result=step.result,
        decided_by=step.decided_by,
        decided_at=step.decided_at,
    )


async def _steps(session: AsyncSession, proposal: Proposal) -> list[ProposalStep]:
    query = select(ProposalStep).where(ProposalStep.proposal_id == proposal.id).order_by(ProposalStep.n)
    return list(await session.scalars(query))


async def _out(session: AsyncSession, proposal: Proposal) -> ProposalOut:
    return ProposalOut(
        id=proposal.id,
        session_id=proposal.session_id,
        turn_id=proposal.turn_id,
        summary=proposal.summary,
        created_at=proposal.created_at,
        steps=[_step_out(s) for s in await _steps(session, proposal)],
    )


# ── proposing ───────────────────────────────────────────────────────────────


@dataclass
class _Sim:
    """A model's draft as it would be on accept, changed step by step in memory."""

    model: Model
    draft_id: uuid.UUID | None
    content: Content
    added: dict[uuid.UUID, int] = field(default_factory=dict)  # a type this proposal adds → its step


@dataclass
class _Planned:
    n: int
    kind: str
    target: dict[str, Any]
    args: dict[str, Any]
    after: set[int] = field(default_factory=set)
    keys: set[str] = field(default_factory=set)
    issues: list[str] = field(default_factory=list)
    sim: _Sim | None = None
    shape: NodeTypeShape | EdgeTypeShape | None = None  # the type it touches, as it ends up


def _find(content: Content, name: str) -> NodeTypeShape | EdgeTypeShape | None:
    return content.node_type_named(name) or next((e for e in content.edge_types if e.name == name), None)


def _ref(
    sim: _Sim, plan: _Planned, name: str, want: type[NodeTypeShape] | type[EdgeTypeShape] | None = None
) -> NodeTypeShape | EdgeTypeShape | None:
    """The type ``name`` in the simulated draft; records what the step needs, or an issue."""
    found = _find(sim.content, name)
    if found is None:
        plan.issues.append(f"{sim.model.name} has no type named {name}.")
        return None
    if want is not None and not isinstance(found, want):
        plan.issues.append(f"{name} is not a {'node' if want is NodeTypeShape else 'edge'} type.")
        return None
    if found.key in sim.added:
        plan.after.add(sim.added[found.key])
    else:
        plan.keys.add(str(found.key))
    return found


def _type_target(sim: _Sim, shape: NodeTypeShape | EdgeTypeShape) -> dict[str, Any]:
    target = {
        "model": sim.model.name,
        "model_id": str(sim.model.id),
        "type": shape.name,
        "on": "node" if isinstance(shape, NodeTypeShape) else "edge",
    }
    if shape.key not in sim.added:  # a type this proposal adds has no key until it is accepted
        target["type_key"] = str(shape.key)
    return target


def _rename_clash(sim: _Sim, plan: _Planned, shape: Any, name: str | None) -> bool:
    if name is not None and name != shape.name and _find(sim.content, name) is not None:
        plan.issues.append(f"{sim.model.name} already has a type named {name}.")
        return True
    return False


def _add_node(sim: _Sim, plan: _Planned, args: NodeTypeIn) -> None:
    plan.target |= {"type": args.name, "on": "node"}
    if _find(sim.content, args.name) is not None:
        plan.issues.append(f"{sim.model.name} already has a type named {args.name}.")
        return
    shape = NodeTypeShape(name=args.name, label=args.label, description=args.description, properties=args.properties)
    sim.content.node_types.append(shape)
    sim.added[shape.key] = plan.n
    plan.shape = shape


def _add_edge(sim: _Sim, plan: _Planned, args: EdgeTypeIn) -> None:
    plan.target |= {"type": args.name, "on": "edge"}
    source, target = _ref(sim, plan, args.source, NodeTypeShape), _ref(sim, plan, args.target, NodeTypeShape)
    if _find(sim.content, args.name) is not None:
        plan.issues.append(f"{sim.model.name} already has a type named {args.name}.")
    if source is None or target is None or plan.issues:
        return
    shape = EdgeTypeShape(
        name=args.name,
        type=args.type,
        source_key=source.key,
        target_key=target.key,
        description=args.description,
        properties=args.properties,
    )
    sim.content.edge_types.append(shape)
    sim.added[shape.key] = plan.n
    plan.shape = shape


def _patch(sim: _Sim, plan: _Planned, found: Any, args: NodeTypePatch | EdgeTypePatch) -> None:
    """Change a node or edge type in the simulated draft as its patch would."""
    ends: dict[str, Any] = {}
    if isinstance(args, EdgeTypePatch):
        ends = {e: _ref(sim, plan, getattr(args, e), NodeTypeShape) for e in ("source", "target") if getattr(args, e)}
    if _rename_clash(sim, plan, found, args.name) or None in ends.values():
        return
    for name in ("name", "description", "properties"):
        if getattr(args, name) is not None:
            setattr(found, name, getattr(args, name))
    unset = "label" if isinstance(args, NodeTypePatch) else "type"  # null is a value: back to the name
    if unset in args.model_fields_set:
        setattr(found, unset, getattr(args, unset))
    for end, shape in ends.items():
        setattr(found, f"{end}_key", shape.key)


def _remove(sim: _Sim, plan: _Planned, found: NodeTypeShape | EdgeTypeShape) -> None:
    if isinstance(found, EdgeTypeShape):
        sim.content.edge_types.remove(found)
    else:
        joined = sorted(e.name for e in sim.content.edge_types if found.key in (e.source_key, e.target_key))
        if joined:
            plan.issues.append(f"{found.name} is joined by {', '.join(joined)}; remove those edge types first.")
            return
        sim.content.node_types.remove(found)
    plan.shape = None


def _simulate(sim: _Sim, plan: _Planned, step: StepIn, args: BaseModel | None) -> None:
    """Apply ``step`` to the simulated draft, or record why it would not fit."""
    plan.target = {"model": sim.model.name, "model_id": str(sim.model.id)}
    if isinstance(args, NodeTypeIn):
        _add_node(sim, plan, args)
        return
    if isinstance(args, EdgeTypeIn):
        _add_edge(sim, plan, args)
        return
    assert step.type is not None
    kind = step.kind
    want = NodeTypeShape if kind.startswith("node_type") else EdgeTypeShape if kind.startswith("edge_type") else None
    found = _ref(sim, plan, step.type, want)
    if found is None:
        plan.target |= {"type": step.type}
        return
    plan.target = _type_target(sim, found)
    plan.shape = found
    if isinstance(args, NodeTypePatch | EdgeTypePatch):
        _patch(sim, plan, found, args)
    elif kind.endswith("_type.remove"):
        _remove(sim, plan, found)
    else:
        _simulate_property(plan, found, step, args)


def _simulate_property(
    plan: _Planned, owner: NodeTypeShape | EdgeTypeShape, step: StepIn, args: BaseModel | None
) -> None:
    name = args.name if isinstance(args, Property) else step.property
    plan.target["property"] = name
    existing = next((p for p in owner.properties if p.name == name), None)
    if step.kind == "property.add":
        assert isinstance(args, Property)
        if existing is not None:
            plan.issues.append(f"{owner.name} already has {name}.")
            return
        owner.properties = [*owner.properties, args]
        return
    if existing is None:
        plan.issues.append(f"{owner.name} has no property {name}.")
        return
    if step.kind == "property.remove":
        owner.properties = [p for p in owner.properties if p.name != name]
        return
    try:
        changed = Property.model_validate(existing.model_dump() | step.args)
    except ValidationError as error:
        plan.issues.append(f"{owner.name}.{name}: {error.errors()[0]['msg']}.")
        return
    owner.properties = [changed if p.name == name else p for p in owner.properties]


def _check_stitch(plan: _Planned, data: StitchIn, published: dict[str, Content]) -> None:
    plan.target = {"from": f"{data.from_model}.{data.from_type}", "to": f"{data.to_model}.{data.to_type}"}
    if data.from_model == data.to_model:
        plan.issues.append("A stitch joins two different models; inside one model, use an edge type.")
        return
    ends = ((data.from_model, data.from_type, data.from_property), (data.to_model, data.to_type, data.to_property))
    for model, type_name, prop in ends:
        content = published.get(model)
        found = content.node_type_named(type_name) if content else None
        if found is None:
            plan.issues.append(f"{model}.{type_name} is not in a published version; publish it before stitching.")
        elif data.kind is StitchKind.ANCHOR and not any(p.name == prop for p in found.properties):
            plan.issues.append(f"{model}.{type_name} has no property {prop}.")


def _parse(raw: dict[str, Any], i: int) -> tuple[StepIn, BaseModel | None]:
    """A step as the LLM wrote it, with its ``args`` read as what the hand-made function takes."""
    try:
        step = StepIn.model_validate(raw)
        if step.kind != "stitch.declare" and not step.model:
            raise ValidationFailed(f"Step {i} ({step.kind}) needs the model it changes.")
        if step.kind not in ("node_type.add", "edge_type.add", "stitch.declare") and not step.type:
            raise ValidationFailed(f"Step {i} ({step.kind}) needs the type it changes.")
        if step.kind in ("property.change", "property.remove") and not step.property:
            raise ValidationFailed(f"Step {i} ({step.kind}) needs the property it changes.")
        if step.kind == "property.change":
            Property.model_validate({"name": step.property} | step.args)  # only fields a property has
        model = ARGS.get(step.kind)
        return step, model.model_validate(step.args) if model else None
    except ValidationError as error:
        first = error.errors()[0]
        where = ".".join(str(p) for p in first["loc"])
        raise ValidationFailed(f"Step {i}: {where} {first['msg']}.") from None


def _needs(step: StepIn, args: BaseModel | None) -> set[str]:
    """The type names ``step`` reads in its model."""
    if isinstance(args, EdgeTypeIn):
        return {args.source, args.target}
    names = {step.type} if step.type and step.kind not in ("node_type.add", "stitch.declare") else set()
    if isinstance(args, EdgeTypePatch):
        names |= {e for e in (args.source, args.target) if e}
    return names


def _provides(step: StepIn, args: BaseModel | None) -> str | None:
    """The type name ``step`` makes in its model: one it adds, or a new name."""
    if isinstance(args, NodeTypeIn | EdgeTypeIn):
        return args.name
    if isinstance(args, NodeTypePatch | EdgeTypePatch) and args.name and args.name != step.type:
        return args.name
    return None


def _next(left: list[tuple[StepIn, BaseModel | None]], sims: dict[str, _Sim]) -> int:
    """The first step, in the order written, that has what it needs; the first left if none has.

    A step waits only while a type it reads is missing from the draft and a step still
    left would make it (added, or renamed to it); a node type's removal waits for the
    edge type removals left in its model.
    """

    def ready(i: int) -> bool:
        step, args = left[i]
        if step.model is None:
            return True
        others = [s for j, s in enumerate(left) if j != i and s[0].model == step.model]
        made = {_provides(*s) for s in others}
        if any(_find(sims[step.model].content, name) is None and name in made for name in _needs(step, args)):
            return False
        return step.kind != "node_type.remove" or all(s.kind != "edge_type.remove" for s, _ in others)

    return next((i for i in range(len(left)) if ready(i)), 0)


async def propose(
    session: AsyncSession,
    graph: Graph,
    session_id: uuid.UUID,
    turn_id: uuid.UUID,
    summary: str,
    steps: list[dict[str, Any]],
) -> ProposalOut:
    """Check ``steps`` against the drafts as they would be on accept, and save them as a proposal.

    Steps keep the order written, except that a step reading a type a later step makes
    (adds, or renames to) moves after it. A malformed step refuses the whole proposal,
    so the LLM can write it again; a step that would not fit is kept with its issues, so
    the person sees why.
    """
    if not steps:
        raise ValidationFailed("A proposal needs at least one step.")
    parsed = [_parse(raw, i) for i, raw in enumerate(steps, 1)]
    sims: dict[str, _Sim] = {}
    for model_name in dict.fromkeys(s.model for s, _ in parsed if s.model is not None):
        model = await get_model(session, graph, model_name)
        draft = await draft_version(session, model)
        version = draft or await active_version(session, model)
        content = await version_content(session, version) if version else Content()
        sims[model_name] = _Sim(model, draft.id if draft else None, content)
    published: dict[str, Content] | None = None
    plans: list[_Planned] = []
    while parsed:
        step, args = parsed.pop(_next(parsed, sims))
        plan = _Planned(n=len(plans) + 1, kind=step.kind, target={}, args=step.args)
        if args is not None:
            plan.args = args.model_dump(mode="json", exclude_unset=True)
        if step.kind == "stitch.declare":
            assert isinstance(args, StitchIn)
            if published is None:
                published = {m.name: c for m, c in await actives(session, graph)}
            _check_stitch(plan, args, published)
        else:
            assert step.model is not None
            plan.sim = sims[step.model]
            _simulate(plan.sim, plan, step, args)
        plans.append(plan)
    last = {id(p.shape): p for p in plans if p.shape is not None}  # publish issues go on a type's last step
    for plan in last.values():
        assert plan.sim is not None and plan.shape is not None
        name = plan.shape.name
        plan.issues += [
            f"On publish: {i.message}"
            for i in validate_content(plan.sim.content)
            if i.where == name or i.where.startswith(f"{name}.")
        ]
    proposal = Proposal(session_id=session_id, turn_id=turn_id, graph_id=graph.id, summary=summary or "Changes")
    session.add(proposal)
    await session.flush()
    for plan in plans:
        base: dict[str, Any] = {"issues": plan.issues, "after": sorted(plan.after)}
        if plan.sim is not None:
            base |= {"draft": str(plan.sim.draft_id) if plan.sim.draft_id else None, "keys": sorted(plan.keys)}
        session.add(
            ProposalStep(
                proposal_id=proposal.id, n=plan.n, kind=plan.kind, target=plan.target, args=plan.args, base=base
            )
        )
    await session.flush()
    await session.refresh(proposal)
    return await _out(session, proposal)


# ── deciding ────────────────────────────────────────────────────────────────


class _Stale(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


async def _own(session: AsyncSession, ctx: Context, proposal_id: uuid.UUID) -> Proposal:
    """The person's proposal in the Graph; another person's is not found."""
    proposal = await session.get(Proposal, proposal_id)
    owner = await session.scalar(select(Session.user_id).where(Session.id == proposal.session_id)) if proposal else None
    if proposal is None or proposal.graph_id != ctx.graph.id or owner != ctx.principal.user_id:
        raise NotFound(f"No proposal {proposal_id} in {ctx.graph.name}.")
    return proposal


def _open_step(steps: list[ProposalStep], n: int) -> ProposalStep:
    step = next((s for s in steps if s.n == n), None)
    if step is None:
        raise NotFound(f"The proposal has no step {n}.")
    if step.state is not StepState.OPEN:
        raise Conflict(f"Step {n} is already {step.state.value}.")
    return step


def _located(content: Content, target: dict[str, Any]) -> NodeTypeShape | EdgeTypeShape:
    """The type a step changes in the draft: by key, or by name when this proposal added it."""
    types: list[Any] = content.node_types if target["on"] == "node" else content.edge_types
    key = target.get("type_key")
    found = next((t for t in types if (str(t.key) == key if key else t.name == target["type"])), None)
    if found is None:
        raise _Stale(f"The draft no longer has {target['type']}.")
    return found


def _properties(owner: NodeTypeShape | EdgeTypeShape, step: ProposalStep) -> list[Property]:
    name = step.target["property"]
    existing = next((p for p in owner.properties if p.name == name), None)
    if step.kind == "property.add":
        if existing is not None:
            raise _Stale(f"{owner.name} already has {name}.")
        return [*owner.properties, Property.model_validate(step.args)]
    if existing is None:
        raise _Stale(f"{owner.name} no longer has {name}.")
    if step.kind == "property.remove":
        return [p for p in owner.properties if p.name != name]
    changed = Property.model_validate(existing.model_dump() | step.args)
    return [changed if p.name == name else p for p in owner.properties]


async def _change(session: AsyncSession, model: Model, content: Content, step: ProposalStep) -> None:
    """Apply one draft step through the function that does it by hand."""
    kind, args = step.kind, step.args
    if kind == "node_type.add":
        await add_node_type(session, model, NodeTypeIn.model_validate(args))
        return
    if kind == "edge_type.add":
        await add_edge_type(session, model, EdgeTypeIn.model_validate(args))
        return
    found = _located(content, step.target)
    if kind == "node_type.change":
        await update_node_type(session, model, found.key, NodeTypePatch.model_validate(args))
    elif kind == "node_type.remove":
        await remove_node_type(session, model, found.key)
    elif kind == "edge_type.change":
        await update_edge_type(session, model, found.key, EdgeTypePatch.model_validate(args))
    elif kind == "edge_type.remove":
        await remove_edge_type(session, model, found.key)
    elif isinstance(found, NodeTypeShape):
        await update_node_type(session, model, found.key, NodeTypePatch(properties=_properties(found, step)))
    else:
        await update_edge_type(session, model, found.key, EdgeTypePatch(properties=_properties(found, step)))


async def _apply(session: AsyncSession, ctx: Context, step: ProposalStep, steps: list[ProposalStep]) -> dict[str, Any]:
    """Check ``step`` again and apply it as the person; what it made, or ``_Stale``."""
    try:
        if step.kind == "stitch.declare":
            acting = Acting(session, ctx.pool, ctx.principal, ctx.settings, ctx.record)
            connector = await guarded_graph(acting, ctx.graph.id)
            data = StitchIn.model_validate(step.args)
            stitch = await declare_stitch(session, ctx.graph, connector, data, created_by=ctx.principal.user_id)
            return {"stitch": str(stitch.id)}
        model = await session.get(Model, uuid.UUID(step.target["model_id"]))
        if model is None:
            raise _Stale(f"The model {step.target['model']} is gone.")
        draft = await draft_version(session, model)
        base = step.base.get("draft")
        started = {s.result.get("started") for s in steps if s.result}  # drafts this proposal started
        if (base is not None and (draft is None or str(draft.id) != base)) or (
            base is None and draft is not None and str(draft.id) not in started
        ):
            raise _Stale(f"{model.name}'s draft changed since this was proposed: it was published or discarded.")
        new = None
        if draft is None:
            draft = await start_draft(session, model)
            new = str(draft.id)
        content = await version_content(session, draft)
        keys = {str(t.key) for t in [*content.node_types, *content.edge_types]}
        if not set(step.base.get("keys", [])) <= keys:
            raise _Stale(f"A type this step reads is gone from {model.name}'s draft.")
        await _change(session, model, content, step)
        return {"draft": draft.number, **({"started": new} if new else {})}
    except (ValidationFailed, Conflict, NotFound, ValidationError) as error:
        reason = error.detail if isinstance(error, ValidationFailed | Conflict | NotFound) else str(error)
        raise _Stale(reason) from None


async def get_proposal(ctx: Context, proposal_id: uuid.UUID) -> ProposalOut:
    """The person's proposal with its steps."""
    async with ctx.database.session() as session:
        return await _out(session, await _own(session, ctx, proposal_id))


async def accept_step(ctx: Context, proposal_id: uuid.UUID, n: int) -> ProposalOut:
    """Accept step ``n`` as the person: checked again, then applied; a stale step is saved stale and refused."""
    try:
        async with ctx.database.session() as session:
            proposal = await _own(session, ctx, proposal_id)
            steps = await _steps(session, proposal)
            step = _open_step(steps, n)
            if not ctx.principal.can_model:
                raise PermissionDenied("Accepting a change to a model or a stitch needs a modeller.")
            waiting = [s.n for s in steps if s.n in step.base.get("after", []) and s.state is StepState.OPEN]
            if waiting:
                raise ValidationFailed(f"Accept step {waiting[0]} first: step {n} needs it.")
            step.result = await _apply(session, ctx, step, steps)
            step.state, step.decided_by, step.decided_at = StepState.ACCEPTED, ctx.principal.user_id, datetime.now(UTC)
            return await _out(session, proposal)
    except _Stale as stale:
        async with ctx.database.session() as session:
            await session.execute(
                update(ProposalStep)
                .where(
                    ProposalStep.proposal_id == proposal_id, ProposalStep.n == n, ProposalStep.state == StepState.OPEN
                )
                .values(
                    state=StepState.STALE,
                    reason=stale.reason,
                    decided_by=ctx.principal.user_id,
                    decided_at=datetime.now(UTC),
                )
            )
        raise ProposalStale(f"Step {n} no longer fits: {stale.reason}") from None


async def reject_step(ctx: Context, proposal_id: uuid.UUID, n: int) -> ProposalOut:
    """Reject step ``n``; nothing changes but the step."""
    async with ctx.database.session() as session:
        proposal = await _own(session, ctx, proposal_id)
        step = _open_step(await _steps(session, proposal), n)
        step.state, step.decided_by, step.decided_at = StepState.REJECTED, ctx.principal.user_id, datetime.now(UTC)
        return await _out(session, proposal)


async def accept_all(ctx: Context, proposal_id: uuid.UUID) -> ProposalOut:
    """Accept every open step in order, each on its own; stops at the first that is stale or refused."""
    async with ctx.database.session() as session:
        proposal = await _own(session, ctx, proposal_id)
        open_steps = [s.n for s in await _steps(session, proposal) if s.state is StepState.OPEN]
    for n in open_steps:
        await accept_step(ctx, proposal_id, n)
    return await get_proposal(ctx, proposal_id)


def block(proposal: ProposalOut) -> dict[str, Any]:
    """The ``proposal`` block the person sees."""
    return {"kind": "proposal", **proposal.model_dump(mode="json", include={"id", "summary", "steps"})}
