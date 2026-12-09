"""A World's conditions: per node or edge type, a tree of ``all`` and ``any`` groups whose leaves are a plan's Filter.

A condition is a filter like time and region, free of their fixed shapes: any
property of the type, any op that fits its range, and groups to nest them. The
neighbourhood's seed condition is the same tree. Each is checked against the
active versions when a World is saved, and compiled to database keys when a read
runs::

    check_condition("Codebase.package", shape, condition)   # WorldInvalid with the reason
    tree = compiled(condition, shape)       # a MatchCondition; None while a property it reads is gone
    names = read_properties(condition)      # what a publish may not drop
"""

import uuid
from typing import Any

from pydantic import BaseModel, TypeAdapter
from sqlalchemy import ForeignKey
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from invana.backend.connectors.sources.graph.base import MatchAll, MatchAny, MatchCondition, MatchFilter
from invana.backend.core.db import Base
from invana.backend.ontology.errors import WorldInvalid
from invana.backend.ontology.models.base import EdgeTypeShape, NodeTypeShape
from invana.backend.ontology.queryplan.ir import Filter, filter_problem

MAX_DEPTH = 3  # levels of groups
MAX_LEAVES = 20  # per type


class AllOf(BaseModel):
    """A group that holds when every one of its conditions holds."""

    all: list[Condition]


class AnyOf(BaseModel):
    """A group that holds when at least one of its conditions holds."""

    any: list[Condition]


Condition = Filter | AllOf | AnyOf  # a leaf, or a group of conditions
AllOf.model_rebuild()
AnyOf.model_rebuild()
CONDITION: TypeAdapter[Condition] = TypeAdapter(Condition)  # reads a stored condition back


class WorldCondition(Base):
    """The condition one type's elements must pass in one World, by lineage key."""

    __tablename__ = "world_type_conditions"

    world_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("worlds.id", ondelete="CASCADE"), primary_key=True)
    model_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ontology_models.id", ondelete="CASCADE"), primary_key=True)
    type_key: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    condition: Mapped[dict[str, Any]] = mapped_column(JSONB)  # a Condition, properties by model name


def _children(c: Condition) -> list[Condition] | None:
    """A group's conditions; None for a leaf."""
    if isinstance(c, AllOf):
        return c.all
    if isinstance(c, AnyOf):
        return c.any
    return None


def leaves(c: Condition) -> list[Filter]:
    """Every leaf of ``c``, in order."""
    children = _children(c)
    return [c] if children is None else [leaf for one in children for leaf in leaves(one)]  # type: ignore[list-item]


def read_properties(c: Condition) -> set[str]:
    """The property names ``c`` reads."""
    return {leaf.property for leaf in leaves(c)}


def check_condition(type_name: str, shape: NodeTypeShape | EdgeTypeShape, c: Condition) -> None:
    """Refuse ``c`` on ``type_name`` with ``WorldInvalid`` naming what does not fit: an empty group, more than
    ``MAX_DEPTH`` levels of groups or ``MAX_LEAVES`` leaves, a property the type lacks or that is multivalued, an op
    its range does not take."""

    def walk(one: Condition, depth: int) -> None:
        children = _children(one)
        if children is None:
            return
        if not children:
            raise WorldInvalid(f"The condition on {type_name} has an empty group.")
        if depth > MAX_DEPTH:
            raise WorldInvalid(f"The condition on {type_name} nests more than {MAX_DEPTH} levels of groups.")
        for child in children:
            walk(child, depth + 1)

    walk(c, 1)
    found = leaves(c)
    if len(found) > MAX_LEAVES:
        raise WorldInvalid(f"The condition on {type_name} has {len(found)} filters; at most {MAX_LEAVES}.")
    for leaf in found:
        prop = next((p for p in shape.properties if p.name == leaf.property), None)
        if prop is None:
            raise WorldInvalid(f"{type_name} has no property {leaf.property!r}.")
        if prop.multivalued:
            raise WorldInvalid(f"{type_name}.{prop.name} holds several values, so a condition cannot read it.")
        if problem := filter_problem(type_name, prop, leaf):
            raise WorldInvalid(problem)


def compiled(c: Condition, shape: NodeTypeShape | EdgeTypeShape) -> MatchCondition | None:
    """``c`` in database keys; None when a property it reads is gone from ``shape``."""
    children = _children(c)
    if children is not None:
        each = [compiled(one, shape) for one in children]
        if any(one is None for one in each):
            return None
        return MatchAll(all=each) if isinstance(c, AllOf) else MatchAny(any=each)  # type: ignore[arg-type]
    assert isinstance(c, Filter)
    prop = next((p for p in shape.properties if p.name == c.property), None)
    return None if prop is None else MatchFilter(key=prop.db_key, op=c.op, value=c.value)
