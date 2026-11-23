"""Check a QueryPlan against the active versions, its World and the guardrails, and resolve it.

A valid plan comes back as a ``Resolved``: the ``Match`` a compiler turns into a
query (labels, types and keys only), with the World's window and region filters
added, and what the runner needs to name and guard the result. An invalid one
comes back as its issues, every one at once::

    resolved, issues = await validate(session, graph, plan)
"""

from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.connectors.sources.graph.base import Match, MatchFilter, MatchHop, MatchNode
from invana.backend.graphs.graphs import Graph
from invana.backend.ontology.models.base import EdgeTypeShape, NodeTypeShape, Property, PropertyRole, Range
from invana.backend.ontology.models.store import actives
from invana.backend.ontology.queryplan.ir import Filter, PlanIssue, QueryPlan, Step
from invana.backend.ontology.scope.guardrails import Guarded, GuardrailRule, guarded
from invana.backend.ontology.scope.world import World, world_lens
from invana.backend.ontology.stitches import StitchKind, StitchMatch, StitchOut, StitchState, list_stitches

ORDERED = {Range.INT, Range.FLOAT, Range.MONEY, Range.DATE, Range.DATETIME, Range.STRING}
OPS_BY_RANGE = {  # which ops a property's range takes; point takes none
    "eq": set(Range) - {Range.POINT},
    "ne": set(Range) - {Range.POINT},
    "in": set(Range) - {Range.POINT},
    "lt": ORDERED,
    "lte": ORDERED,
    "gt": ORDERED,
    "gte": ORDERED,
    "contains": {Range.STRING},
}


@dataclass
class Resolved:
    """A valid plan, resolved: the match, and the model names of what it returns."""

    match: Match
    world: World | None
    node_types: dict[str, NodeTypeShape] = field(default_factory=dict)  # Model.type → shape, for every type it reads
    edge_types: dict[str, tuple[str, list[Property]]] = field(default_factory=dict)  # db type → (model name, props)
    guarded: Guarded = field(default_factory=Guarded)


@dataclass
class _Scope:
    seen_types: dict[str, NodeTypeShape]
    all_types: set[str]
    seen_edges: dict[str, tuple[str, EdgeTypeShape]]  # Model.edge → (model, shape)
    all_edges: set[str]
    seen_stitches: list[StitchOut]
    all_stitches: list[StitchOut]
    names: dict[str, dict[Any, str]]  # model → node type key → name


async def _scope(session: AsyncSession, graph: Graph, plan: QueryPlan) -> tuple[World | None, _Scope]:
    world, view = await world_lens(session, graph, plan.world)
    models = await actives(session, graph)
    active = [s for s in await list_stitches(session, graph) if s.state is StitchState.ACTIVE]
    return world, _Scope(
        seen_types={f"{m.name}.{t.name}": t for m, c in view.models for t in c.node_types},
        all_types={f"{m.name}.{t.name}" for m, c in models for t in c.node_types},
        seen_edges={f"{m.name}.{e.name}": (m.name, e) for m, c in view.models for e in c.edge_types},
        all_edges={f"{m.name}.{e.name}" for m, c in models for e in c.edge_types},
        seen_stitches=[s for s in view.stitches if s.crossable],
        all_stitches=active,
        names={m.name: {t.key: t.name for t in c.node_types} for m, c in models},
    )


class _Check:
    def __init__(self, scope: _Scope, guards: Guarded) -> None:
        self.scope = scope
        self.guards = guards
        self.issues: list[PlanIssue] = []

    def issue(self, code: str, where: str, message: str) -> None:
        self.issues.append(PlanIssue(code=code, where=where, message=message))

    def node_type(self, name: str, where: str) -> NodeTypeShape | None:
        if name in self.scope.seen_types:
            if name in self.guards.types:
                self.issue("plan.guarded", where, f"{name} never leaves this Graph.")
                return None
            return self.scope.seen_types[name]
        if name in self.scope.all_types:
            self.issue("plan.out_of_world", where, f"{name} is outside this World.")
        else:
            self.issue("plan.unknown_type", where, f"No active version has a node type {name}.")
        return None

    def filters(self, type_name: str, shape: NodeTypeShape, where: list[Filter], at: str) -> list[MatchFilter]:
        found = []
        for i, f in enumerate(where):
            here = f"{at}.where[{i}]"
            prop = next((p for p in shape.properties if p.name == f.property), None)
            if prop is None:
                self.issue("plan.unknown_property", here, f"{type_name} has no property {f.property}.")
            elif self.guards.rule(type_name, prop.name) is GuardrailRule.NEVER_LEAVES:
                self.issue("plan.guarded", here, f"{type_name}.{prop.name} never leaves this Graph.")
            elif prop.range not in OPS_BY_RANGE[f.op]:
                self.issue("plan.bad_filter", here, f"{f.op} does not fit {type_name}.{prop.name}, a {prop.range}.")
            elif f.op == "in" and not isinstance(f.value, list):
                self.issue("plan.bad_filter", here, f"in takes a list of values for {type_name}.{prop.name}.")
            else:
                found.append(MatchFilter(key=prop.db_key, op=f.op, value=f.value))
        return found

    def stitch(self, via: str, before: str, after: str, at: str) -> StitchOut | None:
        def ends(s: StitchOut) -> set[str]:
            return {f"{s.from_model}.{s.from_type}", f"{s.to_model}.{s.to_type}"}

        def named(s: StitchOut) -> bool:
            if via == "anchor":
                return s.kind is StitchKind.ANCHOR and ends(s) == {before, after}
            return s.kind is StitchKind.RELATIONSHIP and s.name == via

        found = next((s for s in self.scope.seen_stitches if named(s)), None)
        if found is not None:
            return found
        if any(named(s) for s in self.scope.all_stitches):
            self.issue("plan.out_of_world", at, f"The stitch {via} is outside this World, or not crossable.")
        elif via == "anchor":
            self.issue("plan.bad_step", at, f"No anchor stitch joins {before} and {after}.")
        else:
            self.issue("plan.unknown_edge", at, f"No active version or stitch has an edge named {via}.")
        return None


def _joins(source: str, target: str, before: str, after: str, direction: str) -> bool:
    forward, backward = (source, target) == (before, after), (source, target) == (after, before)
    return {"out": forward, "in": backward, "both": forward or backward}[direction]


def _world_filters(world: World | None, shape: NodeTypeShape) -> list[MatchFilter]:
    if world is None:
        return []
    found = []
    for p in shape.properties:
        if p.role is PropertyRole.TIME:
            if world.window_from:
                found.append(MatchFilter(key=p.db_key, op="gte", value=world.window_from.isoformat()))
            if world.window_to:
                found.append(MatchFilter(key=p.db_key, op="lte", value=world.window_to.isoformat()))
        if p.role is PropertyRole.GEO and world.regions:
            found.append(MatchFilter(key=p.db_key, op="in", value=list(world.regions)))
    return found


def _edge_hop(check: _Check, resolved: Resolved, step: Step, before: str, at: str) -> MatchHop | None:
    """The hop along a model's own edge type, or ``None`` with an issue recorded."""
    scope = check.scope
    if step.via not in scope.seen_edges:
        check.issue("plan.out_of_world", at, f"{step.via} is outside this World.")
        return None
    model, edge = scope.seen_edges[step.via]
    names = scope.names[model]
    source, end = f"{model}.{names.get(edge.source_key)}", f"{model}.{names.get(edge.target_key)}"
    if not _joins(source, end, before, step.to, step.direction):
        check.issue("plan.bad_step", at, f"{step.via} does not join {before} {step.direction} to {step.to}.")
        return None
    resolved.edge_types[edge.db_type] = (step.via, edge.properties)
    return MatchHop(type=edge.db_type, direction=step.direction, node=MatchNode(label=""))


def _stitch_hop(
    check: _Check, resolved: Resolved, step: Step, before: str, target: NodeTypeShape | None, at: str
) -> MatchHop | None:
    """The hop across a stitch, or ``None`` with an issue recorded."""
    stitch = check.stitch(step.via, before, step.to, at)
    if stitch is None:
        return None
    if stitch.kind is StitchKind.ANCHOR:
        forward = f"{stitch.from_model}.{stitch.from_type}" == before
        pair = (stitch.from_property, stitch.to_property) if forward else (stitch.to_property, stitch.from_property)
        keys = _anchor_keys(resolved.node_types.get(before), target, pair)
        fold = stitch.match is StitchMatch.CASE_INSENSITIVE
        if keys is None:
            if target is not None and before in resolved.node_types:
                check.issue(
                    "plan.bad_step", at, f"The anchor between {before} and {step.to} joins a property it lacks."
                )
            return None
        return MatchHop(anchor=keys, fold=fold, node=MatchNode(label=""))
    ends = (f"{stitch.from_model}.{stitch.from_type}", f"{stitch.to_model}.{stitch.to_type}")
    if not _joins(*ends, before, step.to, step.direction) or not stitch.type or not stitch.name:
        check.issue("plan.bad_step", at, f"{step.via} does not join {before} {step.direction} to {step.to}.")
        return None
    resolved.edge_types[stitch.type] = (stitch.name, [])
    return MatchHop(type=stitch.type, direction=step.direction, node=MatchNode(label=""))


async def validate(session: AsyncSession, graph: Graph, plan: QueryPlan) -> tuple[Resolved | None, list[PlanIssue]]:
    """Resolve ``plan``, or return every issue that stops it."""
    world, scope = await _scope(session, graph, plan)
    check = _Check(scope, await guarded(session, graph))
    resolved = Resolved(match=Match(start=MatchNode(label=""), limit=plan.limit), world=world, guarded=check.guards)

    start = check.node_type(plan.start.type, "start")
    if start is not None:
        resolved.node_types[plan.start.type] = start
        where = check.filters(plan.start.type, start, plan.start.where, "start")
        resolved.match.start = MatchNode(label=start.db_label, where=where + _world_filters(world, start))
    before = plan.start.type
    for i, step in enumerate(plan.steps):
        at = f"steps[{i}]"
        target = check.node_type(step.to, f"{at}.to")
        if step.via in scope.all_edges:
            hop = _edge_hop(check, resolved, step, before, at)
        else:
            hop = _stitch_hop(check, resolved, step, before, target, at)
        if target is not None:
            resolved.node_types[step.to] = target
            where = check.filters(step.to, target, step.where, at)
            if hop is not None:
                hop.node = MatchNode(label=target.db_label, where=where + _world_filters(world, target))
                resolved.match.hops.append(hop)
        before = step.to
    return (None, check.issues) if check.issues else (resolved, [])


def _anchor_keys(
    before: NodeTypeShape | None, after: NodeTypeShape | None, pair: tuple[str | None, str | None]
) -> tuple[str, str] | None:
    if before is None or after is None:
        return None
    left = next((p.db_key for p in before.properties if p.name == pair[0]), None)
    right = next((p.db_key for p in after.properties if p.name == pair[1]), None)
    return (left, right) if left and right else None
