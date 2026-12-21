"""``model.propose``: the proposal kinds that change models and stitches, checked against the draft as it would be on
accept, and applied as the person through the functions that do it by hand.

The check applies the steps in order to each model's draft in memory, each seeing the ones before it, and changes no
model. Each step keeps what it changes (``target``), what it sets (``args``) and what it was proposed against
(``base``: the draft's id and the type keys it reads). Steps keep the order written, except that a step reading a type a
later step makes (adds, or renames to) moves after it. Accepting a step checks it again: a draft is started when the
model has none, and a step whose draft was published or discarded, or whose type is gone, is ``Stale``::

    result = await call(run, "propose", {"summary": "Add iata", "steps": [
        {"kind": "property.add", "model": "AirRoutes", "type": "airport", "args": {"name": "iata"}},
    ]})
"""

import uuid
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, ConfigDict, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.access.record.recorder import AccessAction, add_governance_event
from invana.backend.ai.proposals import (
    Planned,
    ProposalStep,
    Proposing,
    Stale,
    StaysOpen,
    StepIn,
    Written,
    step_refused,
)
from invana.backend.ai.tools.registry import kind, skill
from invana.backend.core.errors import ValidationFailed
from invana.backend.graphdata.run import Acting, guarded_graph
from invana.backend.ontology.actors import Caller, caller_of
from invana.backend.ontology.errors import PublishPrecheckFailed, VersionInvalid
from invana.backend.ontology.models.base import Content, EdgeTypeShape, Model, NodeTypeShape, Property, Range
from invana.backend.ontology.models.publish import publish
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
from invana.backend.ontology.recount import recount_after_publish
from invana.backend.ontology.stitches import StitchIn, StitchKind, declare_stitch, stitches_dropped_by

if TYPE_CHECKING:
    from invana.backend.ai.runtime import Context

MODEL_PROPOSE = skill("model.propose", "Propose model changes")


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


def _require(w: Written) -> None:
    """Refuse a model step that does not name what it changes, or a property change to fields a property lacks."""
    step = w.step
    if step.kind != "stitch.declare" and not step.model:
        raise ValidationFailed(f"Step {w.i} ({step.kind}) needs the model it changes.")
    if step.kind not in ("node_type.add", "edge_type.add", "stitch.declare") and not step.type:
        raise ValidationFailed(f"Step {w.i} ({step.kind}) needs the type it changes.")
    if step.kind in ("property.change", "property.remove") and not step.property:
        raise ValidationFailed(f"Step {w.i} ({step.kind}) needs the property it changes.")
    if step.kind == "property.change":
        try:
            Property.model_validate({"name": step.property} | step.args)  # only fields a property has
        except ValidationError as error:
            raise step_refused(w.i, error) from None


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


async def check_model(p: Proposing, written: list[Written]) -> None:
    """Check model and stitch steps against the drafts as they would be on accept, and add them to the proposal.

    A step that would not fit is kept with its issues, so the person sees why; ``On publish:`` issues (a type with no
    key) go on the last step that touches the type.
    """
    assert p.graph is not None  # a model kind needs the session's Graph
    for w in written:
        _require(w)
    parsed = [(w.step, w.args) for w in written]
    sims: dict[str, _Sim] = {}
    for model_name in dict.fromkeys(s.model for s, _ in parsed if s.model is not None):
        model = await get_model(p.session, p.graph, model_name)
        draft = await draft_version(p.session, model)
        version = draft or await active_version(p.session, model)
        content = await version_content(p.session, version) if version else Content()
        sims[model_name] = _Sim(model, draft.id if draft else None, content)
    published: dict[str, Content] | None = None
    first = len(p.planned) + 1  # this check's steps are numbered after those already planned
    plans: list[_Planned] = []
    while parsed:
        step, args = parsed.pop(_next(parsed, sims))
        plan = _Planned(n=first + len(plans), kind=step.kind, target={}, args=step.args)
        if args is not None:
            plan.args = args.model_dump(mode="json", exclude_unset=True)
        if step.kind == "stitch.declare":
            assert isinstance(args, StitchIn)
            if published is None:
                published = {m.name: c for m, c in await actives(p.session, p.graph)}
            _check_stitch(plan, args, published)
        else:
            assert step.model is not None
            plan.sim = sims[step.model]
            _simulate(plan.sim, plan, step, args)
        plans.append(plan)
    last = {id(x.shape): x for x in plans if x.shape is not None}  # publish issues go on a type's last step
    for plan in last.values():
        assert plan.sim is not None and plan.shape is not None
        name = plan.shape.name
        plan.issues += [
            f"On publish: {i.message}"
            for i in validate_content(plan.sim.content)
            if i.where == name or i.where.startswith(f"{name}.")
        ]
    for plan in plans:
        base = {}
        if plan.sim is not None:
            base = {"draft": str(plan.sim.draft_id) if plan.sim.draft_id else None, "keys": sorted(plan.keys)}
        p.planned.append(Planned(plan.kind, plan.target, plan.args, base, plan.issues, plan.after))


def _located(content: Content, target: dict[str, Any]) -> NodeTypeShape | EdgeTypeShape:
    """The type a step changes in the draft: by key, or by name when this proposal added it."""
    types: list[Any] = content.node_types if target["on"] == "node" else content.edge_types
    key = target.get("type_key")
    found = next((t for t in types if (str(t.key) == key if key else t.name == target["type"])), None)
    if found is None:
        raise Stale(f"The draft no longer has {target['type']}.")
    return found


def _properties(owner: NodeTypeShape | EdgeTypeShape, step: ProposalStep) -> list[Property]:
    name = step.target["property"]
    existing = next((p for p in owner.properties if p.name == name), None)
    if step.kind == "property.add":
        if existing is not None:
            raise Stale(f"{owner.name} already has {name}.")
        return [*owner.properties, Property.model_validate(step.args)]
    if existing is None:
        raise Stale(f"{owner.name} no longer has {name}.")
    if step.kind == "property.remove":
        return [p for p in owner.properties if p.name != name]
    changed = Property.model_validate(existing.model_dump() | step.args)
    return [changed if p.name == name else p for p in owner.properties]


async def _change(session: AsyncSession, model: Model, content: Content, step: ProposalStep, actor: Caller) -> None:
    """Apply one draft step through the function that does it by hand, as the person, naming the proposal."""
    kind, args = step.kind, step.args
    by = {"actor": actor, "proposal_id": step.proposal_id}
    if kind == "node_type.add":
        await add_node_type(session, model, NodeTypeIn.model_validate(args), **by)
        return
    if kind == "edge_type.add":
        await add_edge_type(session, model, EdgeTypeIn.model_validate(args), **by)
        return
    found = _located(content, step.target)
    if kind == "node_type.change":
        await update_node_type(session, model, found.key, NodeTypePatch.model_validate(args), **by)
    elif kind == "node_type.remove":
        await remove_node_type(session, model, found.key, **by)
    elif kind == "edge_type.change":
        await update_edge_type(session, model, found.key, EdgeTypePatch.model_validate(args), **by)
    elif kind == "edge_type.remove":
        await remove_edge_type(session, model, found.key, **by)
    elif isinstance(found, NodeTypeShape):
        await update_node_type(session, model, found.key, NodeTypePatch(properties=_properties(found, step)), **by)
    else:
        await update_edge_type(session, model, found.key, EdgeTypePatch(properties=_properties(found, step)), **by)


async def accept_model(
    session: AsyncSession, ctx: Context, step: ProposalStep, steps: list[ProposalStep]
) -> dict[str, Any]:
    """Check a model or stitch step again and apply it as the person; what it made, or ``Stale``."""
    assert ctx.graph is not None  # a model step's proposal is in its Graph
    if step.kind == "stitch.declare":
        acting = Acting(session, ctx.pool, ctx.principal, ctx.settings, ctx.record)
        connector = await guarded_graph(acting, ctx.graph.id)
        data = StitchIn.model_validate(step.args)
        stitch = await declare_stitch(session, ctx.graph, connector, data, created_by=ctx.principal.user_id)
        return {"stitch": str(stitch.id)}
    model = await session.get(Model, uuid.UUID(step.target["model_id"]))
    if model is None:
        raise Stale(f"The model {step.target['model']} is gone.")
    draft = await draft_version(session, model)
    base = step.base.get("draft")
    started = {s.result.get("started") for s in steps if s.result}  # drafts this proposal started
    if (base is not None and (draft is None or str(draft.id) != base)) or (
        base is None and draft is not None and str(draft.id) not in started
    ):
        raise Stale(f"{model.name}'s draft changed since this was proposed: it was published or discarded.")
    new = None
    if draft is None:
        draft = await start_draft(session, model, created_by=ctx.principal.user_id)
        new = str(draft.id)
    content = await version_content(session, draft)
    keys = {str(t.key) for t in [*content.node_types, *content.edge_types]}
    if not set(step.base.get("keys", [])) <= keys:
        raise Stale(f"A type this step reads is gone from {model.name}'s draft.")
    await _change(session, model, content, step, caller_of(ctx.principal))
    return {"draft": draft.number, **({"started": new} if new else {})}


RANGES = "|".join(Range)  # what a property's range may be, as the LLM is told it: string|int|float|…

for name, args, hint in (
    ("node_type.add", NodeTypeIn, f"{{name, label?, properties?: [{{name, range?: {RANGES}, key?}}]}}"),
    ("node_type.change", NodeTypePatch, "the fields to change"),
    ("node_type.remove", None, "none"),
    ("edge_type.add", EdgeTypeIn, "{name, source, target, type?}"),
    ("edge_type.change", EdgeTypePatch, "the fields to change"),
    ("edge_type.remove", None, "none"),
    ("property.add", Property, f"{{name, range?: {RANGES} (string when left out), key?, required?, index?}}"),
    ("property.change", None, "the fields to change"),
    ("property.remove", None, "none"),
    (
        "stitch.declare",
        StitchIn,
        "{kind: anchor|relationship, from_model, from_type, to_model, to_type, from_property?, to_property?, type?}",
    ),
):
    kind(name, MODEL_PROPOSE, args, hint, check_model, accept_model, graph=True)


# ── publish ──

MODEL_KINDS = frozenset(
    {
        "node_type.add",
        "node_type.change",
        "node_type.remove",
        "edge_type.add",
        "edge_type.change",
        "edge_type.remove",
        "property.add",
        "property.change",
        "property.remove",
    }
)


class PublishIn(BaseModel):
    """A publish step's note, as History shows it."""

    model_config = ConfigDict(extra="forbid")

    note: str = ""


async def check_publish(p: Proposing, written: list[Written]) -> None:
    """Add each publish step after the model steps of its model in this proposal; one with nothing to publish, or
    with a draft that would be refused, keeps the issue."""
    assert p.graph is not None  # a model kind needs the session's Graph
    for w in written:
        if not w.step.model:
            raise ValidationFailed(f"Step {w.i} (model.publish) needs the model it publishes.")
        model = await get_model(p.session, p.graph, w.step.model)
        changes = {
            n
            for n, plan in enumerate(p.planned, 1)
            if plan.kind in MODEL_KINDS and plan.target.get("model") == model.name
        }
        draft = await draft_version(p.session, model)
        issues: list[str] = []
        if draft is None and not changes:
            issues.append(f"{model.name} has no draft to publish.")
        elif draft is not None and not changes:
            issues += [f"On publish: {i.message}" for i in validate_content(await version_content(p.session, draft))]
        args = w.args.model_dump(mode="json") if w.args is not None else {}
        target = {"model": model.name, "model_id": str(model.id)}
        base = {"draft": str(draft.id) if draft else None}
        p.planned.append(Planned("model.publish", target, args, base, issues, changes))


async def accept_publish(
    session: AsyncSession, ctx: Context, step: ProposalStep, steps: list[ProposalStep]
) -> dict[str, Any]:
    """Publish the model's draft as the person, as by hand: recount drift and conformance, then preview the load
    steps that waited for it. Answers the version it made; ``StaysOpen`` when the draft would not publish as it
    stands, so the step can be accepted once it is fixed; ``Stale`` when the draft moved."""
    from invana.backend.ai.tools.loads import after_publish  # noqa: PLC0415 - loads registers after model

    assert ctx.graph is not None
    model = await session.get(Model, uuid.UUID(step.target["model_id"]))
    if model is None:
        raise Stale(f"The model {step.target['model']} is gone.")
    draft = await draft_version(session, model)
    base = step.base.get("draft")
    started = {s.result.get("started") for s in steps if s.result}  # drafts this proposal started
    if draft is None or (base is not None and str(draft.id) != base) or (base is None and str(draft.id) not in started):
        raise Stale(f"{model.name}'s draft changed since this was proposed: it was published or discarded.")
    acting = Acting(session, ctx.pool, ctx.principal, ctx.settings, ctx.record)
    note = PublishIn.model_validate(step.args).note
    connector = await guarded_graph(acting, ctx.graph.id)
    dropped = await stitches_dropped_by(session, model, await version_content(session, draft))
    try:
        version = await publish(
            session,
            model,
            connector,
            note=note,
            publisher_id=ctx.principal.user_id,
            schema=ctx.schema,
        )
    except (VersionInvalid, PublishPrecheckFailed) as refused:  # fixed in the draft, then accepted again
        raise StaysOpen(refused) from None
    if ctx.record is not None:
        await add_governance_event(
            session,
            AccessAction.MODEL_PUBLISHED,
            ctx.record.context,
            graph_id=ctx.graph.id,
            user_id=ctx.principal.user_id,
            model_id=model.id,
            username=ctx.principal.username,
            via=ctx.principal.via,
            detail={"model": model.name, "number": version.number, "note": note, "proposal": str(step.proposal_id)},
        )
        for stitch in dropped:  # the stitches the publish removed, each its own event, as by hand
            await add_governance_event(
                session,
                AccessAction.STITCH_REMOVED,
                ctx.record.context,
                graph_id=ctx.graph.id,
                user_id=ctx.principal.user_id,
                username=ctx.principal.username,
                via=ctx.principal.via,
                detail={
                    "graph": ctx.graph.name,
                    "stitch": str(stitch.id),
                    "before": stitch.model_dump(mode="json", exclude={"updated_at"}),
                    "after": None,
                    "by_publish": model.name,
                    "proposal": str(step.proposal_id),
                },
            )
    await recount_after_publish(session, ctx.graph, connector, ctx.schema)  # as a publish by hand does
    await after_publish(session, ctx, step, steps)
    return {"version": version.number}


kind(
    "model.publish",
    MODEL_PROPOSE,
    PublishIn,
    "{note?}, with the model it publishes; after its model steps",
    check_publish,
    accept_publish,
    graph=True,
)
