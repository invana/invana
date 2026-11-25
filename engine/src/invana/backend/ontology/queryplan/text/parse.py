"""Typed text read into a QueryPlan in a World: names resolved, the plan validated, every issue on its line.

``parse_text`` reads the text (``read_cypher``), resolves each bare name against
the models the World sees, validates the plan as ``…/query`` would, and maps
every issue back to the line and column that wrote it. Nothing reaches the
database::

    result = await parse_text(session, graph, principal, language="cypher", text=text, world="ports")
    result.plan       # the QueryPlan, or None when there is any issue
    result.issues     # every issue at once, in the order of the text
"""

from collections import defaultdict
from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.access.identity.models import Principal
from invana.backend.graphs.graphs import Graph
from invana.backend.ontology.models.base import Content, Model
from invana.backend.ontology.models.store import actives
from invana.backend.ontology.queryplan.ir import PlanIssue, QueryPlan
from invana.backend.ontology.queryplan.text.cypher import Position, TextPlan, read_cypher
from invana.backend.ontology.queryplan.validator import validate
from invana.backend.ontology.scope.access import require_world
from invana.backend.ontology.scope.guardrails import GuardrailRule, guarded
from invana.backend.ontology.scope.world import world_lens

type Language = Literal["cypher"]


class ParseRequest(BaseModel):
    """Text to read into a plan, in the World ``world`` (the default one when absent)."""

    language: Language
    text: str = Field(max_length=20_000)
    world: str | None = None


class ParseResult(BaseModel):
    """The plan when the text reads and validates, else ``None``; and every issue, each on its line."""

    plan: QueryPlan | None
    issues: list[PlanIssue]


class _Names:
    """Bare names to ``Model.name``: the one model the World sees with it, else the one hidden model that has it."""

    def __init__(self, seen: list[tuple[Model, Content]], active: list[tuple[Model, Content]]) -> None:
        self.seen_types, self.all_types = self._index(seen, "node"), self._index(active, "node")
        self.seen_edges, self.all_edges = self._index(seen, "edge"), self._index(active, "edge")
        self.ambiguous: list[PlanIssue] = []

    @staticmethod
    def _index(models: list[tuple[Model, Content]], kind: str) -> dict[str, list[str]]:
        found: dict[str, list[str]] = defaultdict(list)
        for model, content in models:
            for shape in content.node_types if kind == "node" else content.edge_types:
                found[shape.name].append(model.name)
        return found

    def resolve(self, name: str, where: str, *, edge: bool) -> str:
        if "." in name or (edge and name == "anchor"):
            return name
        seen = (self.seen_edges if edge else self.seen_types).get(name, [])
        if len(seen) > 1:
            models = " and ".join(sorted(seen))
            message = f"{name} is in {models}; write `{sorted(seen)[0]}.{name}`."
            self.ambiguous.append(PlanIssue(code="plan.ambiguous_type", where=where, message=message))
            return name
        found = seen or (self.all_edges if edge else self.all_types).get(name, [])
        return f"{found[0]}.{name}" if found else name  # a hidden one is out of the World; none, unknown or a stitch


def _place(issue: PlanIssue, at: dict[str, Position]) -> PlanIssue:
    """``issue`` with the line and column of the nearest part of the plan it names."""
    if issue.line is not None:
        return issue
    path = issue.where
    while path and path not in at:
        path = path.rpartition(".")[0]
    if path in at:
        issue.line, issue.column = at[path]
    return issue


async def parse_text(
    session: AsyncSession,
    graph: Graph,
    principal: Principal,
    *,
    language: Language,
    text: str,
    world: str | None = None,
) -> ParseResult:
    """``text`` in ``language`` read into a plan in ``world``; ``WorldDenied`` unless the caller may use it."""
    world_row, view = await world_lens(session, graph, world)
    await require_world(session, graph, world_row, principal)
    read: TextPlan = read_cypher(text)
    if read.plan is None:
        return ParseResult(plan=None, issues=read.issues)

    names = _Names(view.models, await actives(session, graph))
    plan = read.plan.model_copy(deep=True, update={"world": world})
    plan.start.type = names.resolve(plan.start.type, "start", edge=False)
    for i, step in enumerate(plan.steps):
        step.via = names.resolve(step.via, f"steps[{i}]", edge=True)
        step.to = names.resolve(step.to, f"steps[{i}].to", edge=False)
    _, found = await validate(session, graph, plan, principal)
    unread = {i.where for i in names.ambiguous} | {i.where.rpartition(".")[0] for i in names.ambiguous}
    issues = read.issues + names.ambiguous + [i for i in found if i.where not in unread]

    guards = await guarded(session, graph)
    shapes = {f"{m.name}.{t.name}": t for m, c in view.models for t in c.node_types}
    for returned in read.returns:
        type_name = plan.start.type if returned.node == 0 else plan.steps[returned.node - 1].to
        shape = shapes.get(type_name)
        if shape is None:
            continue  # the validator has named the type
        line, column = returned.at
        if not any(p.name == returned.property for p in shape.properties):
            message = f"{type_name} has no property {returned.property}."
            issues.append(PlanIssue(code="plan.unknown_property", where="return", message=message, line=line,
                                    column=column))  # fmt: skip
        elif guards.rule(type_name, returned.property) is GuardrailRule.NEVER_LEAVES:
            message = f"{type_name}.{returned.property} never leaves this Graph."
            issues.append(PlanIssue(code="plan.guarded", where="return", message=message, line=line, column=column))

    placed = [_place(i, read.at) for i in issues]
    placed.sort(key=lambda i: (i.line or 0, i.column or 0))
    return ParseResult(plan=None if placed else plan, issues=placed)
