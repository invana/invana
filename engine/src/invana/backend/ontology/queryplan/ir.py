"""A QueryPlan: a typed query over the model's node and edge types, never database names.

A plan starts at a node type, takes up to three steps along edge types or
stitches, and returns up to ``limit`` paths::

    plan = QueryPlan(
        start=Start(type="AirRoutes.airport", where=[Filter(property="code", op="eq", value="LHR")]),
        steps=[Step(via="AirRoutes.route", to="AirRoutes.airport")],
    )
"""

from typing import Any, Literal

from pydantic import BaseModel, Field

from invana.backend.connectors.sources.graph.base import FilterOp
from invana.backend.ontology.models.base import Property, Range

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


class Filter(BaseModel):
    """A condition on one property, by its model name."""

    property: str
    op: FilterOp
    value: Any


def filter_problem(type_name: str, prop: Property, f: Filter) -> str | None:
    """Why ``f`` cannot filter ``prop`` of ``type_name``, or None: an op its range does not take, or ``in`` without a
    list."""
    if prop.range not in OPS_BY_RANGE[f.op]:
        return f"{f.op} does not fit {type_name}.{prop.name}, a {prop.range}."
    if f.op == "in" and not isinstance(f.value, list):
        return f"in takes a list of values for {type_name}.{prop.name}."
    return None


class Start(BaseModel):
    """Where a plan starts: a node type, as ``Model.type``, filtered."""

    type: str
    where: list[Filter] = []


class Step(BaseModel):
    """One step: along an edge type (``Model.edge``), a relationship stitch (its name) or ``anchor``.

    ``where`` filters the node it reaches; ``edge_where`` the edge it crosses, which only an edge type has.
    """

    via: str
    direction: Literal["out", "in", "both"] = "out"
    to: str  # Model.type
    where: list[Filter] = []
    edge_where: list[Filter] = []


class QueryPlan(BaseModel):
    """A start, up to three steps, and how many paths to return, in a World (the default one when absent)."""

    world: str | None = None
    start: Start
    steps: list[Step] = Field(default=[], max_length=3)
    limit: int = Field(default=25, ge=1, le=200)


class GroupBy(BaseModel):
    """What an aggregate groups by: a property of the node at path position ``at`` (0 the start, ``i`` ``steps[i-1]``),
    a date or datetime one optionally cut to a ``bucket``."""

    at: int = 0
    property: str
    bucket: Literal["day", "week", "month", "year"] | None = None


class Measure(BaseModel):
    """One number per group: ``count`` of paths, or ``sum``, ``avg``, ``min``, ``max`` of a numeric property."""

    name: str  # a slug, unique in the aggregate
    fn: Literal["count", "sum", "avg", "min", "max"]
    at: int = 0
    property: str | None = None  # none for count


class Order(BaseModel):
    """How the groups are ordered: by a measure's name, or ``group``."""

    by: str
    desc: bool = True


class Aggregate(BaseModel):
    """A plan's matched paths, grouped and measured: rows of a group and its numbers instead of paths.

    ``plan.limit`` is ignored: every matched path counts. ``limit`` is the group rows returned::

        routes = [Step(via="AirRoutes.route", to="AirRoutes.airport")]
        Aggregate(
            plan=QueryPlan(start=Start(type="AirRoutes.airport"), steps=routes),
            group_by=GroupBy(property="code"),
            measures=[Measure(name="routes_out", fn="count")],
        )
    """

    plan: QueryPlan
    group_by: GroupBy | None = None
    measures: list[Measure] = []
    order: Order | None = None
    limit: int = Field(default=25, ge=1, le=200)


class PlanIssue(BaseModel):
    """One reason a plan cannot run."""

    code: str  # plan.unknown_type, plan.unknown_property, plan.unknown_edge, plan.bad_step, …
    where: str  # start, steps[0], steps[1].where[0]; text, for an issue in typed text itself
    message: str
    line: int | None = None  # 1-based, where typed text wrote it
    column: int | None = None  # 1-based
