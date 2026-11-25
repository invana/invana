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


class Filter(BaseModel):
    """A condition on one property, by its model name."""

    property: str
    op: FilterOp
    value: Any


class Start(BaseModel):
    """Where a plan starts: a node type, as ``Model.type``, filtered."""

    type: str
    where: list[Filter] = []


class Step(BaseModel):
    """One step: along an edge type (``Model.edge``), a relationship stitch (its name) or ``anchor``."""

    via: str
    direction: Literal["out", "in", "both"] = "out"
    to: str  # Model.type
    where: list[Filter] = []


class QueryPlan(BaseModel):
    """A start, up to three steps, and how many paths to return, in a World (the default one when absent)."""

    world: str | None = None
    start: Start
    steps: list[Step] = Field(default=[], max_length=3)
    limit: int = Field(default=25, ge=1, le=200)


class PlanIssue(BaseModel):
    """One reason a plan cannot run."""

    code: str  # plan.unknown_type, plan.unknown_property, plan.unknown_edge, plan.bad_step, …
    where: str  # start, steps[0], steps[1].where[0]; text, for an issue in typed text itself
    message: str
    line: int | None = None  # 1-based, where typed text wrote it
    column: int | None = None  # 1-based
