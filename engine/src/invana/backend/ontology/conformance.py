"""Conformance: the nodes whose values break the rules the active versions declare.

Drift compares a model's structure with the database's; conformance counts values. Per node type of an active version
and per rule a property declares (``required``, ``min``, ``max``, ``values``, ``unique``), the connector counts the
nodes that break it, with the same rules the publish pre-check reads. A check replaces a type's rows, so the table
holds the last count of every rule; it runs after a publish, after a load settles (for the type it wrote), and on
**Check again**::

    await check(session, graph, connector)                      # every type of every active version
    await check(session, graph, connector, type_keys={load.type_key})
    page = await conformance(session, graph)                    # the rules, their counts, the Graph's total

The Graph's total is the sum of the rules' counts: a node breaking two rules counts twice, since the connector counts
per rule. Each check also sets the day's ``breaking`` in ``graph_daily``, on the Graph's row and each model's.
"""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel
from sqlalchemy import ForeignKey, delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from invana.backend.access.record.recorder import set_checked
from invana.backend.connectors.guard import Guarded
from invana.backend.connectors.sources.graph.base import ValueRule
from invana.backend.core.db import Base, utcnow
from invana.backend.graphs.graphs import Graph
from invana.backend.ontology.models.base import Content, Model, Property
from invana.backend.ontology.models.hierarchy import flatten
from invana.backend.ontology.models.publish import allowed_values, soft_rules
from invana.backend.ontology.models.store import actives

ConformanceRule = Literal["required", "min", "max", "values", "unique"]


class Conformance(Base):
    """The last count of one rule on one node type of an active version."""

    __tablename__ = "ontology_conformance"

    model_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ontology_models.id", ondelete="CASCADE"), primary_key=True)
    type_key: Mapped[uuid.UUID] = mapped_column(primary_key=True)  # the node type's lineage key
    property: Mapped[str] = mapped_column(primary_key=True)
    rule: Mapped[str] = mapped_column(primary_key=True)  # required, min, max, values, unique
    breaking: Mapped[int]  # nodes that break it, counted by the connector
    checked_at: Mapped[datetime]


class RuleCount(BaseModel):
    """One rule on one type, and the nodes that break it."""

    model: str
    type: str
    type_key: uuid.UUID
    property: str
    rule: ConformanceRule
    limit: str | None  # what the rule allows: 1 for min 1, the values for values
    breaking: int
    checked_at: datetime


class ConformanceTypeCount(BaseModel):
    """One node type, and the nodes breaking its rules, summed over them."""

    model: str
    type: str
    type_key: uuid.UUID
    breaking: int


class ConformanceOut(BaseModel):
    """A Graph's conformance: every rule checked, the breaking ones first, and the engine's counts."""

    breaking: int | None  # nodes breaking a rule, summed over the rules; null before the first check
    checked_at: datetime | None
    rules: int  # rules checked
    types: int  # node types they are on
    in_step: int  # rules no node breaks
    breaking_types: int  # node types with a rule broken
    counts: list[RuleCount]
    by_type: list[ConformanceTypeCount]  # the most broken first


def _rules(p: Property) -> list[tuple[ConformanceRule, ValueRule | None]]:
    """Every rule ``p`` declares, as the connector counts it; ``unique`` is counted as repeats."""
    rules: list[tuple[ConformanceRule, ValueRule | None]] = [(r, v) for r, v in soft_rules(p, None)]  # type: ignore[misc]
    if p.unique or p.key:
        rules.append(("unique", None))
    return rules


def _limit(p: Property, rule: str) -> str | None:
    if rule == "min" and p.constraint:
        return str(p.constraint.min)
    if rule == "max" and p.constraint:
        return str(p.constraint.max)
    if rule == "values":
        return ", ".join(allowed_values(p) or [])
    return None


async def check(
    session: AsyncSession, graph: Graph, connector: Guarded, *, type_keys: set[uuid.UUID] | None = None
) -> None:
    """Count the nodes breaking each rule of the active versions (only ``type_keys`` when given) and store them."""
    now = utcnow()
    for model, content in await actives(session, graph):
        for t in flatten(content).node_types:
            if t.abstract or (type_keys is not None and t.key not in type_keys):
                continue
            await session.execute(
                delete(Conformance).where(Conformance.model_id == model.id, Conformance.type_key == t.key)
            )
            for p in t.properties:
                for rule, value_rule in _rules(p):
                    if value_rule is None:
                        count = (await connector.duplicates(t.db_label, (p.db_key,))).nodes
                    else:
                        count = await connector.violations(t.db_label, p.db_key, value_rule)
                    session.add(
                        Conformance(
                            model_id=model.id,
                            type_key=t.key,
                            property=p.name,
                            rule=rule,
                            breaking=count,
                            checked_at=now,
                        )
                    )
    await session.flush()
    rows = (
        await session.execute(
            select(Conformance.model_id, Conformance.breaking)
            .join(Model, Model.id == Conformance.model_id)
            .where(Model.graph_id == graph.id)
        )
    ).all()
    by_model: dict[uuid.UUID, int] = {}
    for model_id, count in rows:
        by_model[model_id] = by_model.get(model_id, 0) + count
    graph.breaking, graph.breaking_checked_at = sum(by_model.values()), now
    await session.flush()
    await set_checked(session, graph.id, "breaking", graph.breaking, by_model)


async def conformance(session: AsyncSession, graph: Graph) -> ConformanceOut:
    """Every rule checked in ``graph``, the most broken first, with the names and limits the active versions give."""
    shapes: dict[tuple[uuid.UUID, uuid.UUID], tuple[str, Content]] = {}
    for model, content in await actives(session, graph):
        for t in flatten(content).node_types:
            shapes[(model.id, t.key)] = (model.name, Content(node_types=[t]))
    stored = await session.scalars(
        select(Conformance)
        .join(Model, Model.id == Conformance.model_id)
        .where(Model.graph_id == graph.id)
        .order_by(Conformance.breaking.desc())
    )
    counts = []
    for row in stored:
        found = shapes.get((row.model_id, row.type_key))
        if found is None:  # a type no active version holds any more
            continue
        model, content = found
        t = content.node_types[0]
        p = next((q for q in t.properties if q.name == row.property), None)
        counts.append(
            RuleCount(
                model=model,
                type=t.name,
                type_key=t.key,
                property=row.property,
                rule=row.rule,  # type: ignore[arg-type]
                limit=_limit(p, row.rule) if p else None,
                breaking=row.breaking,
                checked_at=row.checked_at,
            )
        )
    by_type: dict[tuple[str, str], ConformanceTypeCount] = {}
    for c in counts:
        blank = ConformanceTypeCount(model=c.model, type=c.type, type_key=c.type_key, breaking=0)
        t = by_type.setdefault((c.model, c.type), blank)
        t.breaking += c.breaking
    return ConformanceOut(
        breaking=graph.breaking,
        checked_at=graph.breaking_checked_at,
        rules=len(counts),
        types=len({(c.model, c.type) for c in counts}),
        in_step=sum(1 for c in counts if c.breaking == 0),
        breaking_types=len({(c.model, c.type) for c in counts if c.breaking}),
        counts=counts,
        by_type=sorted(by_type.values(), key=lambda t: (-t.breaking, t.model, t.type)),
    )
