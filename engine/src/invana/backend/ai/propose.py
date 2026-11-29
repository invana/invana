"""Proposing: the steps of one answer, checked against the draft as it would be on accept.

``propose`` checks every step against the draft as it would be on accept (each step
seeing the ones before it) and saves them; it changes no model. Each step keeps what
it changes (``target``), what it sets (``args``) and what it was proposed against
(``base``: the draft's id, the type keys it reads, the steps it needs, the issues
found then)::

    proposal = await propose(session, graph, session_id, turn_id, "Add iata to airport", [
        {"kind": "property.add", "model": "AirRoutes", "type": "airport", "args": {"name": "iata"}},
    ])
"""

import uuid
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.ai.proposals import ARGS, Proposal, ProposalOut, ProposalStep, StepIn, proposal_out
from invana.backend.core.errors import ValidationFailed
from invana.backend.graphs.graphs import Graph
from invana.backend.ontology.models.base import Content, EdgeTypeShape, Model, NodeTypeShape, Property
from invana.backend.ontology.models.store import (
    EdgeTypeIn,
    EdgeTypePatch,
    NodeTypeIn,
    NodeTypePatch,
    active_version,
    actives,
    draft_version,
    get_model,
    version_content,
)
from invana.backend.ontology.models.validate import validate_content
from invana.backend.ontology.stitches import StitchIn, StitchKind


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
    parent = _ref(sim, plan, args.extends, NodeTypeShape) if args.extends else None
    if args.extends and parent is None:
        return
    shape = NodeTypeShape(
        name=args.name,
        label=args.label,
        description=args.description,
        extends=parent.key if parent else None,
        abstract=args.abstract,
        geo=args.geo,
        status=args.status,
        tags=args.tags,
        properties=args.properties,
    )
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
        status=args.status,
        tags=args.tags,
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
    for name in ("name", "description", "status", "tags", "properties"):
        if getattr(args, name) is not None:
            setattr(found, name, getattr(args, name))
    if isinstance(args, NodeTypePatch) and "geo" in args.model_fields_set:
        found.geo = args.geo if args.geo and (args.geo.lat or args.geo.lon) else None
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
    return await proposal_out(session, proposal)
