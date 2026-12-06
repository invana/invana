"""Guardrails: what may never leave a Graph, or leaves it masked.

A guardrail belongs to the Graph and is in force in every World, the default
one included. Its target names a property (``Model.Type.property``), a property
on every type (``*.property``), every property of a type (``Model.Type``), or
every property a tag reaches (``tag:pii``: tagged itself, or its type or an
ancestor of its type tagged), matched against the active versions. A tag reaches
properties only, so ``never_leaves`` on a tag never hides a whole type::

    found = await target_matches(session, graph, "tag:pii")  # what a target would match, and why, before saving
    in_use = await tags_in_use(session, graph)               # each tag and the properties it reaches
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
from invana.backend.ontology.models.base import TAG, Content, EdgeTypeShape, Model, NodeTypeShape, Property, Status
from invana.backend.ontology.models.hierarchy import lineage, tags_of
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
    target: Mapped[str]  # Model.Type.property, *.property, Model.Type or tag:<tag>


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


class Match(BaseModel):
    """A property a target matches, and why."""

    property: str  # Model.Type.property
    reason: str  # "tagged pii · deprecated"; empty when the name alone matched


class TargetMatches(BaseModel):
    """What a guardrail target would match in the active versions, before it is saved."""

    target: str
    matches: list[Match]
    problem: str | None  # why it cannot be saved; None when it can


class TagUse(BaseModel):
    """A tag carried in the active versions, and how many properties it reaches."""

    tag: str
    properties: int


TAG_TARGET = "tag:"


@dataclass
class Guarded:
    """Every guardrail resolved against the active versions: by ``Model.Type``, the property names and their rule."""

    properties: dict[str, dict[str, GuardrailRule]] = field(default_factory=dict)
    types: set[str] = field(default_factory=set)  # never_leaves on a whole type

    def rule(self, type_name: str, prop: str) -> GuardrailRule | None:
        """The rule on ``prop`` of ``type_name`` (``Model.Type``), never_leaves winning over masked."""
        return self.properties.get(type_name, {}).get(prop)


def _type_tags(content: Content, t: NodeTypeShape | EdgeTypeShape) -> set[str]:
    return tags_of(content, t) if isinstance(t, NodeTypeShape) else set(t.tags)


def reach(models: list[tuple[Model, Content]]) -> list[tuple[str, Property, set[str], bool]]:
    """Every property of the active versions: its ``Model.Type``, the tags that reach it, and whether it or its type
    is deprecated."""
    found = []
    for model, content in models:
        for t in [*content.node_types, *content.edge_types]:
            on_type = _type_tags(content, t)
            for p in t.properties:
                deprecated = Status.DEPRECATED in (t.status, p.status)
                found.append((f"{model.name}.{t.name}", p, on_type | set(p.tags), deprecated))
    return found


def resolve_target(target: str, models: list[tuple[Model, Content]]) -> list[tuple[str, str, str]]:
    """The (``Model.Type``, property, reason) ``target`` names; a type named covers its subtypes."""
    if target.startswith(TAG_TARGET):
        tag = target.removeprefix(TAG_TARGET)
        return [
            (name, p.name, " · ".join([f"tagged {tag}"] + (["deprecated"] if deprecated else [])))
            for name, p, tags, deprecated in reach(models)
            if tag in tags
        ]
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
                    found.append((name, p.name, "deprecated" if Status.DEPRECATED in (t.status, p.status) else ""))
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
    return not target.startswith(TAG_TARGET) and len(parts) == 2 and parts[0] != "*"


def _malformed(target: str) -> str | None:
    """Why ``target`` is not a target at all; ``None`` when it is one."""
    if target.startswith(TAG_TARGET):
        tag = target.removeprefix(TAG_TARGET)
        return None if TAG.match(tag) else f"{tag!r} is not a tag: lowercase letters, digits, - and _."
    parts = target.split(".")
    if len(parts) not in (2, 3) or not all(parts):
        return f"{target!r} is not Model.Type.property, *.property, Model.Type or tag:<tag>."
    return None


async def _out(session: AsyncSession, graph: Graph, rail: Guardrail) -> GuardrailOut:
    return GuardrailOut(
        id=rail.id,
        name=rail.name,
        rule=rail.rule,
        target=rail.target,
        matches=len(resolve_target(rail.target, await actives(session, graph))),
        updated_at=rail.updated_at,
    )


async def target_matches(session: AsyncSession, graph: Graph, target: str) -> TargetMatches:
    """The properties ``target`` names in ``graph``'s active versions, and why it cannot be saved, if it cannot."""
    malformed = _malformed(target)
    if malformed:
        return TargetMatches(target=target, matches=[], problem=malformed)
    models = await actives(session, graph)
    found = [Match(property=f"{t}.{p}", reason=why) for t, p, why in resolve_target(target, models)]
    problem = None if found else f"{target} matches no property in {graph.name}'s active versions."
    return TargetMatches(target=target, matches=found, problem=problem)


async def _check(session: AsyncSession, graph: Graph, target: str) -> None:
    checked = await target_matches(session, graph, target)
    if checked.problem:
        raise GuardrailInvalid(checked.problem)


async def tags_in_use(session: AsyncSession, graph: Graph) -> list[TagUse]:
    """Each tag carried in ``graph``'s active versions, by name, with the number of properties it reaches."""
    counts: dict[str, int] = {}
    for _, _, tags, _ in reach(await actives(session, graph)):
        for tag in tags:
            counts[tag] = counts.get(tag, 0) + 1
    return [TagUse(tag=t, properties=n) for t, n in sorted(counts.items())]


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
        for type_name, prop, _ in resolve_target(rail.target, models):
            rules = out.properties.setdefault(type_name, {})
            if rules.get(prop) is not GuardrailRule.NEVER_LEAVES:
                rules[prop] = rail.rule
    return out
