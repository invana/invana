"""Check a QueryPlan against the active versions, its World and the guardrails, and resolve it.

A valid plan comes back as a ``Resolved``: the ``Match`` a compiler turns into a
query (labels, types and keys only) and the World's Scope, which adds the
World's filters to every node and edge on the path and names and guards the
result. An invalid one comes back as its issues, every one at once. A
``Touched`` passed in is filled with what the plan resolved to, refused or not,
so the query log can count a model's usage::

    touched = Touched()
    resolved, issues = await validate(session, graph, plan, principal, touched)
"""

import re
import uuid
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.access.identity.models import Principal
from invana.backend.connectors.sources.graph.base import (
    Match,
    MatchAggregate,
    MatchFilter,
    MatchGroup,
    MatchHop,
    MatchMeasure,
    MatchNode,
)
from invana.backend.graphs.graphs import Graph
from invana.backend.ontology.models.base import EdgeTypeShape, NodeTypeShape, Property, Range
from invana.backend.ontology.models.hierarchy import labels, lineage
from invana.backend.ontology.models.store import actives
from invana.backend.ontology.queryplan.ir import Aggregate, Filter, Measure, PlanIssue, QueryPlan, Step
from invana.backend.ontology.scope.guardrails import Guarded, GuardrailRule
from invana.backend.ontology.scope.scope import WorldScope, world_scope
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
    scope: WorldScope
    node_types: dict[str, NodeTypeShape] = field(default_factory=dict)  # Model.type → shape, for every type it reads


@dataclass
class Touched:
    """What a plan resolved to, by id and lineage key, so a rename keeps a model's history: its models, its node
    and edge types, the stitches it crossed and the ``type_key:property`` of each property it filtered on."""

    model_ids: set[uuid.UUID] = field(default_factory=set)
    type_keys: set[uuid.UUID] = field(default_factory=set)
    stitch_ids: set[uuid.UUID] = field(default_factory=set)
    filtered: set[str] = field(default_factory=set)


NUMERIC = {Range.INT, Range.FLOAT, Range.MONEY}
DATES = {Range.DATE, Range.DATETIME}
MAX_MEASURES = 4
SLUG = re.compile(r"^[a-z0-9][a-z0-9_-]*$")


@dataclass
class ResolvedAggregate:
    """A valid aggregate, resolved: its plan's ``Resolved``, the group and measures by database key, and the
    ``type_key:property`` of each property it grouped or measured."""

    resolved: Resolved
    aggregate: MatchAggregate
    aggregated: list[str] = field(default_factory=list)


@dataclass
class _Scope:
    seen_types: dict[str, NodeTypeShape]
    all_types: set[str]
    seen_edges: dict[str, tuple[str, EdgeTypeShape]]  # Model.edge → (model, shape)
    all_edges: set[str]
    seen_stitches: list[StitchOut]
    all_stitches: list[StitchOut]
    names: dict[str, dict[Any, str]]  # model → node type key → name
    labels: dict[str, tuple[str, ...]]  # Model.type → the labels a read of it matches, its subtypes' included
    lineage: dict[str, set[str]]  # Model.type → itself and its ancestors, as Model.type
    model_ids: dict[str, uuid.UUID]  # model name → id


async def _scope(
    session: AsyncSession, graph: Graph, plan: QueryPlan, principal: Principal
) -> tuple[WorldScope, _Scope]:
    ws = await world_scope(session, graph, plan.world, principal)
    view = ws.lens
    models = await actives(session, graph)
    active = [s for s in await list_stitches(session, graph) if s.state is StitchState.ACTIVE]
    read_labels, chains = {}, {}
    for m, c in models:
        by_key = {t.key: t.name for t in c.node_types}
        read_labels |= {f"{m.name}.{by_key[k]}": v for k, v in labels(c).items()}
        chains |= {f"{m.name}.{by_key[k]}": {f"{m.name}.{n}" for n in v} for k, v in lineage(c).items()}
    return ws, _Scope(
        seen_types={f"{m.name}.{t.name}": t for m, c in view.models for t in c.node_types},
        all_types={f"{m.name}.{t.name}" for m, c in models for t in c.node_types},
        seen_edges={f"{m.name}.{e.name}": (m.name, e) for m, c in view.models for e in c.edge_types},
        all_edges={f"{m.name}.{e.name}" for m, c in models for e in c.edge_types},
        seen_stitches=[s for s in view.stitches if s.crossable],
        all_stitches=active,
        names={m.name: {t.key: t.name for t in c.node_types} for m, c in models},
        labels=read_labels,
        lineage=chains,
        model_ids={m.name: m.id for m, _ in models},
    )


class _Check:
    def __init__(self, scope: _Scope, guards: Guarded, touched: Touched) -> None:
        self.scope = scope
        self.guards = guards
        self.touched = touched
        self.issues: list[PlanIssue] = []

    def issue(self, code: str, where: str, message: str) -> None:
        self.issues.append(PlanIssue(code=code, where=where, message=message))

    def touch(self, model: str, type_key: uuid.UUID) -> None:
        """Record a type the plan reads, and its model."""
        if model in self.scope.model_ids:
            self.touched.model_ids.add(self.scope.model_ids[model])
        self.touched.type_keys.add(type_key)

    def node_type(self, name: str, where: str) -> NodeTypeShape | None:
        if name in self.scope.seen_types:
            if name in self.guards.types:
                self.issue("plan.guarded", where, f"{name} never leaves this Graph.")
                return None
            shape = self.scope.seen_types[name]
            self.touch(name.partition(".")[0], shape.key)
            return shape
        if name in self.scope.all_types:
            self.issue("plan.out_of_world", where, f"{name} is outside this World.")
        else:
            self.issue("plan.unknown_type", where, f"No active version has a node type {name}.")
        return None

    def labels(self, type_name: str, where: str) -> list[str]:
        """The labels a read of ``type_name`` matches: its own unless abstract, and its subtypes'."""
        found = list(self.scope.labels.get(type_name, ()))
        if not found:
            self.issue("plan.bad_step", where, f"{type_name} is abstract and has no subtypes to read.")
        return found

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
                self.touched.filtered.add(f"{shape.key}:{prop.name}")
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
            self.touched.stitch_ids.add(found.id)
            return found
        if any(named(s) for s in self.scope.all_stitches):
            self.issue("plan.out_of_world", at, f"The stitch {via} is outside this World, or not crossable.")
        elif via == "anchor":
            self.issue("plan.bad_step", at, f"No anchor stitch joins {before} and {after}.")
        else:
            self.issue("plan.unknown_edge", at, f"No active version or stitch has an edge named {via}.")
        return None


def _joins(scope: _Scope, ends: tuple[str, str], before: str, after: str, direction: str) -> bool:
    """Whether an edge between ``ends`` joins ``before`` to ``after``; an end that is a parent joins its subtypes."""

    def at(end: str, type_name: str) -> bool:
        return end in scope.lineage.get(type_name, {type_name})

    source, target = ends
    forward, backward = at(source, before) and at(target, after), at(source, after) and at(target, before)
    return {"out": forward, "in": backward, "both": forward or backward}[direction]


def _edge_hop(check: _Check, resolved: Resolved, step: Step, before: str, at: str) -> MatchHop | None:
    """The hop along a model's own edge type, or ``None`` with an issue recorded."""
    scope = check.scope
    if step.via not in scope.seen_edges:
        check.issue("plan.out_of_world", at, f"{step.via} is outside this World.")
        return None
    model, edge = scope.seen_edges[step.via]
    check.touch(model, edge.key)
    names = scope.names[model]
    source, end = f"{model}.{names.get(edge.source_key)}", f"{model}.{names.get(edge.target_key)}"
    if not _joins(scope, (source, end), before, step.to, step.direction):
        check.issue("plan.bad_step", at, f"{step.via} does not join {before} {step.direction} to {step.to}.")
        return None
    return MatchHop(type=edge.db_type, direction=step.direction, node=MatchNode(labels=[]))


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
        return MatchHop(anchor=keys, fold=fold, node=MatchNode(labels=[]))
    ends = (f"{stitch.from_model}.{stitch.from_type}", f"{stitch.to_model}.{stitch.to_type}")
    if not _joins(check.scope, ends, before, step.to, step.direction) or not stitch.type or not stitch.name:
        check.issue("plan.bad_step", at, f"{step.via} does not join {before} {step.direction} to {step.to}.")
        return None
    return MatchHop(type=stitch.type, direction=step.direction, node=MatchNode(labels=[]))


async def validate(
    session: AsyncSession, graph: Graph, plan: QueryPlan, principal: Principal, touched: Touched | None = None
) -> tuple[Resolved | None, list[PlanIssue]]:
    """Resolve ``plan``, or return every issue that stops it; ``touched`` is filled with what it resolved to."""
    ws, scope = await _scope(session, graph, plan, principal)
    check = _Check(scope, ws.guarded, touched if touched is not None else Touched())
    resolved = Resolved(match=Match(start=MatchNode(labels=[]), limit=plan.limit), scope=ws)
    if ws.broken:
        check.issue("plan.out_of_world", "world", f"This World filters on {', '.join(ws.broken)}, which is gone.")

    start = check.node_type(plan.start.type, "start")
    if start is not None:
        resolved.node_types[plan.start.type] = start
        where = check.filters(plan.start.type, start, plan.start.where, "start")
        resolved.match.start = MatchNode(labels=check.labels(plan.start.type, "start"), where=where)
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
                hop.node = MatchNode(labels=check.labels(step.to, f"{at}.to"), where=where)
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


class _AggregateCheck:
    """The checks of one aggregate over its valid plan: every issue it finds, and what it grouped and measured."""

    def __init__(self, resolved: Resolved, aggregate: Aggregate) -> None:
        self.resolved = resolved
        self.aggregate = aggregate
        self.types = [aggregate.plan.start.type, *(s.to for s in aggregate.plan.steps)]
        self.issues: list[PlanIssue] = []
        self.used: list[str] = []

    def issue(self, code: str, where: str, message: str) -> None:
        self.issues.append(PlanIssue(code=code, where=where, message=message))

    def prop(self, at: int, name: str, where: str, code: str) -> tuple[str, Property] | None:
        """The property ``name`` of the node at ``at``, unless it is not there or guarded."""
        if not 0 <= at < len(self.types):
            self.issue(code, f"{where}.at", f"The path has {len(self.types)} nodes; {at} is not one of them.")
            return None
        type_name = self.types[at]
        shape = self.resolved.node_types[type_name]
        found = next((p for p in shape.properties if p.name == name), None)
        if found is None:
            self.issue("plan.unknown_property", f"{where}.property", f"{type_name} has no property {name}.")
        elif self.resolved.scope.guarded.rule(type_name, found.name) in (
            GuardrailRule.NEVER_LEAVES,
            GuardrailRule.MASKED,
        ):
            self.issue(
                "plan.guarded", f"{where}.property", f"{type_name}.{found.name} is guarded; it is not aggregated."
            )
        else:
            self.used.append(f"{shape.key}:{found.name}")
            return type_name, found
        return None

    def group(self) -> MatchGroup | None:
        g = self.aggregate.group_by
        found = self.prop(g.at, g.property, "group_by", "plan.bad_group") if g else None
        if g is None or found is None:
            return None
        name, prop = found
        if prop.range is Range.POINT or prop.multivalued:
            self.issue("plan.bad_group", "group_by.property", f"{name}.{prop.name} cannot be grouped by.")
        elif g.bucket is not None and prop.range not in DATES:
            self.issue("plan.bad_group", "group_by.bucket", f"{name}.{prop.name} is a {prop.range}, not a date.")
        else:
            return MatchGroup(at=g.at, key=prop.db_key, day=g.bucket is not None)
        return None

    def measure(self, i: int, m: Measure) -> MatchMeasure | None:
        where = f"measures[{i}]"
        if m.fn == "count":
            if m.property is not None:
                self.issue("plan.bad_measure", f"{where}.property", "count takes no property.")
                return None
            return MatchMeasure(name=m.name, fn="count")
        if m.property is None:
            self.issue("plan.bad_measure", f"{where}.property", f"{m.fn} needs a numeric property.")
            return None
        found = self.prop(m.at, m.property, where, "plan.bad_measure")
        if found is not None and found[1].range not in NUMERIC:
            message = f"{found[0]}.{found[1].name} is a {found[1].range}, not a number."
            self.issue("plan.bad_measure", f"{where}.property", message)
        elif found is not None:
            return MatchMeasure(name=m.name, fn=m.fn, at=m.at, key=found[1].db_key)
        return None

    def run(self) -> ResolvedAggregate | None:
        group = self.group()
        measures: list[MatchMeasure] = []
        names: set[str] = set()
        if not self.aggregate.measures or len(self.aggregate.measures) > MAX_MEASURES:
            self.issue("plan.bad_measure", "measures", f"An aggregate takes 1 to {MAX_MEASURES} measures.")
        for i, m in enumerate(self.aggregate.measures):
            if not SLUG.match(m.name) or m.name in names:
                self.issue("plan.bad_measure", f"measures[{i}].name", f"{m.name!r} is not a slug, or is used twice.")
            names.add(m.name)
            found = self.measure(i, m)
            if found is not None:
                measures.append(found)
        order = self.aggregate.order
        if order is not None and order.by != "group" and order.by not in names:
            self.issue("plan.bad_order", "order.by", f"{order.by!r} is neither a measure of this aggregate nor group.")
        if self.issues:
            return None
        return ResolvedAggregate(self.resolved, MatchAggregate(group=group, measures=measures), sorted(set(self.used)))


async def validate_aggregate(
    session: AsyncSession, graph: Graph, aggregate: Aggregate, principal: Principal, touched: Touched | None = None
) -> tuple[ResolvedAggregate | None, list[PlanIssue]]:
    """Resolve ``aggregate``, or return every issue that stops it: its plan's, and if that is valid, its own."""
    resolved, issues = await validate(session, graph, aggregate.plan, principal, touched)
    if resolved is None:
        return None, issues
    check = _AggregateCheck(resolved, aggregate)
    found = check.run()
    return (found, []) if found else (None, check.issues)
