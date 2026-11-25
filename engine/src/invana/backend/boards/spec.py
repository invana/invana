"""A board's spec, its check, and the patches that change it.

A ``BoardSpec`` lays out panels in rows; a panel holds a source, never values. Every
spec and patch is checked before it is saved: every check runs, and any issue refuses
the whole of it with ``BoardInvalid``, every issue listed, so the board is unchanged::

    issues = await check_spec(session, graph, principal, world, spec)
    patched = apply_patch(spec, ops)          # the new spec, what changed, and issues
    issues = patched.issues + await check_spec(session, graph, principal, world, patched.spec, plans=patched.touched)
"""

import re
from dataclasses import dataclass, field
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.access.identity.models import Principal
from invana.backend.core.errors import ValidationFailed
from invana.backend.graphs.graphs import Graph
from invana.backend.ontology.queryplan.ir import Aggregate, GroupBy, Measure, Order, QueryPlan
from invana.backend.ontology.queryplan.validator import Resolved, validate, validate_aggregate
from invana.backend.ontology.scope.world import World

SPEC_VERSION = 1
MAX_PANELS = 12
PLAN_KINDS = ("canvas", "table", "record", "map")  # the kinds read from a plan source
AGGREGATE_KINDS = ("metric", "ranked", "bars", "timeseries")  # the kinds read from an aggregate source
KINDS = (*PLAN_KINDS, *AGGREGATE_KINDS, "narrative")
REFERENCE = re.compile(r"\{([a-z0-9][a-z0-9_-]*)(?:#(\d+))?\.([a-z0-9_-]+)\}")  # {panel#n.measure}
LITERAL_NUMBER = re.compile(r"(?<![A-Za-z0-9_.,])\d+(?:[.,]\d+)*(?![A-Za-z0-9_])")  # 412, 3.5, 1,200; not H1 or A380


class PlanSource(BaseModel):
    """A QueryPlan, read in the board's World; it never names a World of its own."""

    kind: Literal["plan"] = "plan"
    plan: QueryPlan


class AggregateSource(BaseModel):
    """An aggregate over a plan, read in the board's World; the plan never names a World of its own."""

    kind: Literal["aggregate"]
    plan: QueryPlan
    group_by: GroupBy | None = None
    measures: list[Measure] = []
    order: Order | None = None
    limit: int = Field(default=25, ge=1, le=200)

    def aggregate(self, world: str | None) -> Aggregate:
        """The ``Aggregate`` this source is, its plan in ``world``."""
        plan = self.plan.model_copy(update={"world": world})
        return Aggregate(plan=plan, group_by=self.group_by, measures=self.measures, order=self.order, limit=self.limit)


Source = Annotated[PlanSource | AggregateSource, Field(discriminator="kind")]


class Panel(BaseModel):
    """One view on a board, filled from its source."""

    id: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]*$", max_length=40)  # unique on the board
    kind: str  # canvas, table, record, map, metric, ranked, bars, timeseries, narrative
    title: str = ""
    source: Source | None = None  # none for a narrative
    options: dict[str, Any] = {}  # by kind: a narrative's text


class Row(BaseModel):
    """A row of panels: it takes the height left (``fill``), or ``height`` px."""

    panels: list[Panel]
    fill: bool = False
    height: int | None = Field(default=None, ge=80, le=2000)


class BoardSpec(BaseModel):
    """A board's layout: rows of panels."""

    version: Literal[1] = SPEC_VERSION
    rows: list[Row] = []

    def panels(self) -> list[Panel]:
        """Every panel, row by row."""
        return [p for r in self.rows for p in r.panels]


class AddOp(BaseModel):
    """Add ``panel``: after the panel ``after``, at the end of row ``row`` (past the last, a new row), else a new
    last row."""

    op: Literal["add"]
    panel: Panel
    row: int | None = Field(default=None, ge=0)
    after: str | None = None


class ChangeOp(BaseModel):
    """Change a panel's title, source or options; what is not given stays."""

    op: Literal["change"]
    panel: str
    title: str | None = None
    source: Source | None = None
    options: dict[str, Any] | None = None


class RemoveOp(BaseModel):
    """Remove a panel; a row left empty goes with it."""

    op: Literal["remove"]
    panel: str


PatchOp = Annotated[AddOp | ChangeOp | RemoveOp, Field(discriminator="op")]


class BoardIssue(BaseModel):
    """One reason a spec or a patch is refused."""

    code: str  # board.unknown_kind, board.bad_source, …, plan.*, world.denied
    where: str  # rows[0].panels[1].source.plan.start, ops[2]
    message: str


class BoardInvalid(ValidationFailed):
    """A spec or patch refused; raised as its first issue's code, every issue in ``issues``."""

    code = "board.invalid"
    title = "Board not valid"


_ERRORS: dict[str, type[BoardInvalid]] = {}


def board_invalid(issues: list[BoardIssue]) -> BoardInvalid:
    """The error refusing ``issues``: its code the first issue's, its detail every issue."""
    code = issues[0].code
    kind = _ERRORS.setdefault(code, type(f"Board_{code.replace('.', '_')}", (BoardInvalid,), {"code": code}))
    error = kind(" ".join(f"{i.where}: {i.message} ({i.code})" for i in issues))
    error.extra["issues"] = [i.model_dump() for i in issues]
    return error


def _where(spec: BoardSpec, panel_id: str) -> str:
    for r, row in enumerate(spec.rows):
        for p, panel in enumerate(row.panels):
            if panel.id == panel_id:
                return f"rows[{r}].panels[{p}]"
    return panel_id


def _unfit_aggregate(kind: str, source: AggregateSource) -> str | None:
    """Why ``source`` does not suit a figure ``kind``, or ``None`` when it does."""
    group, order = source.group_by, source.order
    if kind == "metric":
        return "A metric panel reads an aggregate with no group_by." if group else None
    if group is None:
        return f"A {kind} panel reads an aggregate with a group_by."
    if kind == "ranked" and (group.bucket or (order and (order.by == "group" or not order.desc))):
        return "A ranked panel groups by a property, not a bucket, and is ordered by a measure, descending."
    if kind == "timeseries" and (not group.bucket or (order and (order.by != "group" or order.desc))):
        return "A timeseries panel groups by a date bucket and is ordered by group, ascending."
    return None


def _unfit(kind: str, source: Any) -> str | None:
    """Why ``source`` is not what a ``kind`` panel reads, or ``None`` when it is."""
    if kind in PLAN_KINDS:
        return None if isinstance(source, PlanSource) else f"A {kind} panel reads a plan."
    if kind not in AGGREGATE_KINDS:
        return f"A {kind} panel reads nothing." if source is not None else None
    if not isinstance(source, AggregateSource):
        return f"A {kind} panel reads an aggregate."
    return _unfit_aggregate(kind, source)


def _fit(panel: Panel, at: str) -> list[BoardIssue]:
    """Whether ``panel``'s source is the one its kind reads, and a figure kind's aggregate suits it."""
    message = _unfit(panel.kind, panel.source)
    return [BoardIssue(code="board.bad_source", where=f"{at}.source", message=message)] if message else []


def text_issues(text: str, held: dict[str, Panel], at: str, family: str = "board") -> list[BoardIssue]:
    """The checks on text that shows a board's numbers (a narrative, a story's caption): every reference reads an
    aggregate panel's value, and no number is written out. ``family`` prefixes the codes."""
    issues: list[BoardIssue] = []
    for found in REFERENCE.finditer(text):
        name, n, key = found.groups()
        source = held[name].source if name in held else None
        if not isinstance(source, AggregateSource):
            message = f"{found.group(0)} names no aggregate panel."
        elif key != "group" and key not in {m.name for m in source.measures}:
            message = f"{found.group(0)}: {name} has no measure {key!r}."
        elif key == "group" and source.group_by is None:
            message = f"{found.group(0)}: {name} is not grouped."
        elif n is not None and not 1 <= int(n) <= source.limit:
            message = f"{found.group(0)}: {name} holds at most {source.limit} rows."
        else:
            continue
        issues.append(BoardIssue(code=f"{family}.bad_reference", where=at, message=message))
    for number in LITERAL_NUMBER.finditer(REFERENCE.sub("", text)):
        message = f"{number.group(0)!r} is written out; refer to a panel's value, as {{panel#1.measure}}."
        issues.append(BoardIssue(code=f"{family}.literal_number", where=at, message=message))
    return issues


def _references(spec: BoardSpec) -> list[BoardIssue]:
    """The checks on narratives."""
    issues: list[BoardIssue] = []
    held = {p.id: p for p in spec.panels()}
    for r, row in enumerate(spec.rows):
        for p, panel in enumerate(row.panels):
            text = panel.options.get("text") if panel.kind == "narrative" else None
            if isinstance(text, str):
                issues += text_issues(text, held, f"rows[{r}].panels[{p}].options.text")
    return issues


def _shape(spec: BoardSpec) -> list[BoardIssue]:
    """The checks that read nothing: kinds, sources, ids, counts."""
    issues: list[BoardIssue] = []
    panels = spec.panels()
    if not panels:
        issues.append(BoardIssue(code="board.empty", where="rows", message="A board needs at least one panel."))
    if len(panels) > MAX_PANELS:
        issues.append(
            BoardIssue(
                code="board.too_many_panels",
                where="rows",
                message=f"A board holds up to {MAX_PANELS} panels; this one has {len(panels)}.",
            )
        )
    seen: set[str] = set()
    for r, row in enumerate(spec.rows):
        for p, panel in enumerate(row.panels):
            at = f"rows[{r}].panels[{p}]"
            if panel.id in seen:
                issues.append(
                    BoardIssue(code="board.duplicate_panel", where=f"{at}.id", message=f"Two panels are {panel.id!r}.")
                )
            seen.add(panel.id)
            if panel.kind not in KINDS:
                issues.append(
                    BoardIssue(
                        code="board.unknown_kind",
                        where=f"{at}.kind",
                        message=f"{panel.kind!r} is not a panel kind; the kinds are {', '.join(KINDS)}.",
                    )
                )
            else:
                issues += _fit(panel, at)
            if panel.source is not None and panel.source.plan.world is not None:
                issues.append(
                    BoardIssue(
                        code="board.bad_source",
                        where=f"{at}.source.plan.world",
                        message="A source reads in the board's World and names none of its own.",
                    )
                )
    return issues + _references(spec)


async def check_spec(
    session: AsyncSession,
    graph: Graph,
    principal: Principal,
    world: World | None,
    spec: BoardSpec,
    *,
    plans: set[str] | None = None,
) -> list[BoardIssue]:
    """Every issue with ``spec``, its plan sources validated in ``world``; ``plans`` limits those to some panels."""
    issues = _shape(spec)
    for panel in spec.panels():
        if panel.source is None or panel.source.plan.world is not None or (plans is not None and panel.id not in plans):
            continue
        name = world.name if world else None
        at = f"{_where(spec, panel.id)}.source.plan"
        if isinstance(panel.source, AggregateSource):
            _, found = await validate_aggregate(session, graph, panel.source.aggregate(name), principal)
            at = f"{_where(spec, panel.id)}.source"
        else:
            resolved, found = await validate(
                session, graph, panel.source.plan.model_copy(update={"world": name}), principal
            )
            if panel.kind == "map" and resolved is not None:
                issues += _unplaced(resolved, f"{_where(spec, panel.id)}.source")
        issues += [BoardIssue(code=i.code, where=f"{at}.{i.where}", message=i.message) for i in found]
    return issues


def _unplaced(resolved: Resolved, at: str) -> list[BoardIssue]:
    """A map's plan answers only types that declare ``geo``; each that does not is named."""
    issues = []
    for name in resolved.node_types:
        scoped = resolved.scope.nodes.get(name)
        if scoped is not None and scoped.geo is None:
            message = f"A map places nodes by their type's geo, and {name} declares none; draw it on a canvas or table."
            issues.append(BoardIssue(code="board.bad_source", where=at, message=message))
    return issues


@dataclass
class Patched:
    """A spec with a patch applied: what it added, changed and removed, and the ops it refused."""

    spec: BoardSpec
    added: list[str] = field(default_factory=list)
    changed: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    issues: list[BoardIssue] = field(default_factory=list)

    def missing(self, i: int, panel_id: str) -> None:
        """Op ``i`` names a panel the board does not hold."""
        message = f"The board holds no panel {panel_id!r}."
        self.issues.append(BoardIssue(code="board.unknown_panel", where=f"ops[{i}]", message=message))

    @property
    def touched(self) -> set[str]:
        """The panels whose sources the patch wrote, so only they are validated again."""
        return set(self.added) | set(self.changed)


def _find(spec: BoardSpec, panel_id: str) -> tuple[int, int] | None:
    for r, row in enumerate(spec.rows):
        for p, panel in enumerate(row.panels):
            if panel.id == panel_id:
                return r, p
    return None


def _add(out: Patched, i: int, op: AddOp) -> None:
    rows = out.spec.rows
    if op.after is not None:
        at = _find(out.spec, op.after)
        if at is None:
            out.missing(i, op.after)
            return
        rows[at[0]].panels.insert(at[1] + 1, op.panel)
    elif op.row is not None and op.row < len(rows):
        rows[op.row].panels.append(op.panel)
    else:
        rows.append(Row(panels=[op.panel]))
    out.added.append(op.panel.id)


def _remove(out: Patched, at: tuple[int, int], panel: str) -> None:
    rows = out.spec.rows
    del rows[at[0]].panels[at[1]]
    if not rows[at[0]].panels:
        del rows[at[0]]
    for done in (out.added, out.changed):
        if panel in done:
            done.remove(panel)
    out.removed.append(panel)


def _change(out: Patched, at: tuple[int, int], op: ChangeOp) -> None:
    panel = out.spec.rows[at[0]].panels[at[1]]
    for name in ("title", "source", "options"):
        if name in op.model_fields_set:
            setattr(panel, name, getattr(op, name))
    if op.panel not in out.added and op.panel not in out.changed:
        out.changed.append(op.panel)


def apply_patch(spec: BoardSpec, ops: list[AddOp | ChangeOp | RemoveOp]) -> Patched:
    """Apply ``ops`` in order, each seeing the ones before, to a copy of ``spec``; an op naming a missing panel is
    an issue."""
    out = Patched(spec=spec.model_copy(deep=True))
    for i, op in enumerate(ops):
        if isinstance(op, AddOp):
            _add(out, i, op)
            continue
        at = _find(out.spec, op.panel)
        if at is None:
            out.missing(i, op.panel)
        elif isinstance(op, RemoveOp):
            _remove(out, at, op.panel)
        else:
            _change(out, at, op)
    return out
