"""Guardrails: what may never leave a Graph, or leaves it masked.

A guardrail belongs to the Graph and is in force in every World, the default
one included. Its target names a property (``Model.Type.property``), a property
on every type (``*.property``) or every property of a type (``Model.Type``),
matched by name against the active versions::

    found = await target_matches(session, graph, "*.email")  # what a target would match, before saving
    rail = await create_guardrail(session, graph, GuardrailIn(name="pii", rule="never_leaves", target="*.email"))
    rules = await guarded(session, graph)    # Guarded: what the validator and the runner enforce
"""

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel
from sqlalchemy import Enum, ForeignKey, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from invana.backend.core.db import Base, HasId, HasTimestamps
from invana.backend.core.errors import NotFound
from invana.backend.graphs.graphs import Graph
from invana.backend.ontology.errors import GuardrailInvalid
from invana.backend.ontology.models.base import Content, Model
from invana.backend.ontology.models.hierarchy import lineage
from invana.backend.ontology.models.store import actives


class GuardrailRule(StrEnum):
    """What a guardrail does to its target."""

    NEVER_LEAVES = "never_leaves"  # never filtered on, never returned
    MASKED = "masked"  # returned as •••


class Guardrail(HasId, HasTimestamps, Base):
    """A rule on what may leave a Graph."""

    __tablename__ = "ontology_guardrails"

    graph_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("graphs.id", ondelete="CASCADE"), index=True)
    name: Mapped[str]
    rule: Mapped[GuardrailRule] = mapped_column(
        Enum(GuardrailRule, name="ontology_guardrail_rule", values_callable=lambda e: [m.value for m in e])
    )
    target: Mapped[str]  # Model.Type.property, *.property or Model.Type


class GuardrailIn(BaseModel):
    """A new guardrail."""

    name: str
    rule: GuardrailRule
    target: str


class GuardrailPatch(BaseModel):
    """What to change on a guardrail; a field left out stays."""

    name: str | None = None
    rule: GuardrailRule | None = None
    target: str | None = None


class GuardrailOut(BaseModel):
    """A guardrail and how many properties it matches in the active versions."""

    id: uuid.UUID
    name: str
    rule: GuardrailRule
    target: str
    matches: int
    updated_at: datetime


class TargetMatches(BaseModel):
    """What a guardrail target would match in the active versions, before it is saved."""

    target: str
    matches: list[str]  # Model.Type.property
    problem: str | None  # why it cannot be saved; None when it can


@dataclass
class Guarded:
    """Every guardrail resolved against the active versions: by ``Model.Type``, the property names and their rule."""

    properties: dict[str, dict[str, GuardrailRule]] = field(default_factory=dict)
    types: set[str] = field(default_factory=set)  # never_leaves on a whole type

    def rule(self, type_name: str, prop: str) -> GuardrailRule | None:
        """The rule on ``prop`` of ``type_name`` (``Model.Type``), never_leaves winning over masked."""
        return self.properties.get(type_name, {}).get(prop)


def _matches(target: str, models: list[tuple[Model, Content]]) -> list[tuple[str, str]]:
    """The (``Model.Type``, property) pairs ``target`` names; a type named covers its subtypes."""
    parts = target.split(".")
    found = []
    for model, content in models:
        chains = lineage(content)
        for t in [*content.node_types, *content.edge_types]:
            name = f"{model.name}.{t.name}"
            names = chains.get(t.key, (t.name,))
            for p in t.properties:
                if (
                    (len(parts) == 3 and parts[0] == model.name and parts[1] in names and parts[2] == p.name)
                    or (len(parts) == 2 and parts[0] == "*" and parts[1] == p.name)
                    or (len(parts) == 2 and parts[0] == model.name and parts[1] in names)
                ):
                    found.append((name, p.name))
    return found


def _types_under(target: str, models: list[tuple[Model, Content]]) -> set[str]:
    """The ``Model.Type`` names a whole-type target covers: the type and its subtypes."""
    model_name, type_name = target.split(".")
    found = {target}
    for model, content in models:
        if model.name == model_name:
            found |= {f"{model.name}.{t.name}" for t in content.node_types if type_name in lineage(content)[t.key]}
    return found


def _whole_type(target: str) -> bool:
    parts = target.split(".")
    return len(parts) == 2 and parts[0] != "*"


async def _out(session: AsyncSession, graph: Graph, rail: Guardrail) -> GuardrailOut:
    return GuardrailOut(
        id=rail.id,
        name=rail.name,
        rule=rail.rule,
        target=rail.target,
        matches=len(_matches(rail.target, await actives(session, graph))),
        updated_at=rail.updated_at,
    )


async def target_matches(session: AsyncSession, graph: Graph, target: str) -> TargetMatches:
    """The properties ``target`` names in ``graph``'s active versions, and why it cannot be saved, if it cannot."""
    if len(target.split(".")) not in (2, 3) or not all(target.split(".")):
        return TargetMatches(
            target=target, matches=[], problem=f"{target!r} is not Model.Type.property, *.property or Model.Type."
        )
    found = [f"{t}.{p}" for t, p in _matches(target, await actives(session, graph))]
    problem = None if found else f"{target} matches no property in {graph.name}'s active versions."
    return TargetMatches(target=target, matches=found, problem=problem)


async def _check(session: AsyncSession, graph: Graph, target: str) -> None:
    checked = await target_matches(session, graph, target)
    if checked.problem:
        raise GuardrailInvalid(checked.problem)


async def list_guardrails(session: AsyncSession, graph: Graph) -> list[GuardrailOut]:
    """Every guardrail of ``graph``, by name, with what it matches."""
    rows = await session.scalars(select(Guardrail).where(Guardrail.graph_id == graph.id).order_by(Guardrail.name))
    return [await _out(session, graph, r) for r in rows]


async def create_guardrail(session: AsyncSession, graph: Graph, data: GuardrailIn) -> GuardrailOut:
    """Add a guardrail whose target matches at least one property; in force at once, in every World."""
    await _check(session, graph, data.target)
    rail = Guardrail(graph_id=graph.id, name=data.name, rule=data.rule, target=data.target)
    session.add(rail)
    await session.flush()
    return await _out(session, graph, rail)


async def _get(session: AsyncSession, graph: Graph, rail_id: uuid.UUID) -> Guardrail:
    rail = await session.get(Guardrail, rail_id)
    if rail is None or rail.graph_id != graph.id:
        raise NotFound(f"{graph.name} has no such guardrail.")
    return rail


async def update_guardrail(
    session: AsyncSession, graph: Graph, rail_id: uuid.UUID, patch: GuardrailPatch
) -> GuardrailOut:
    """Rename a guardrail or change its rule or target."""
    rail = await _get(session, graph, rail_id)
    if patch.target is not None:
        await _check(session, graph, patch.target)
        rail.target = patch.target
    if patch.name is not None:
        rail.name = patch.name
    if patch.rule is not None:
        rail.rule = patch.rule
    await session.flush()
    return await _out(session, graph, rail)


async def delete_guardrail(session: AsyncSession, graph: Graph, rail_id: uuid.UUID) -> None:
    """Delete a guardrail."""
    await session.delete(await _get(session, graph, rail_id))
    await session.flush()


async def guarded(session: AsyncSession, graph: Graph) -> Guarded:
    """Every guardrail of ``graph`` resolved against its active versions."""
    models = await actives(session, graph)
    out = Guarded()
    for rail in await session.scalars(select(Guardrail).where(Guardrail.graph_id == graph.id)):
        if rail.rule is GuardrailRule.NEVER_LEAVES and _whole_type(rail.target):
            out.types |= _types_under(rail.target, models)
        for type_name, prop in _matches(rail.target, models):
            rules = out.properties.setdefault(type_name, {})
            if rules.get(prop) is not GuardrailRule.NEVER_LEAVES:
                rules[prop] = rail.rule
    return out
