"""The assistant's tools: what the LLM may call, each run as the person asking.

Every tool reads through the SDK as the person, so their role, the connections'
tool switches and the default World apply under it. What a tool answers the LLM is
the schema and counts, never a record's values; rows a read finds go to the person as
a block instead. ``propose`` saves a proposal and changes nothing::

    run = ToolRun(database, pool, principal, settings, record, graph_id=graph.id)
    result = await run_tool(run, "find_records", {"model": "AirRoutes", "type": "airport", "q": "Dub"})
    result.text     # for the LLM: {"total": 3, "columns": ["code", "name", ...]}
    result.blocks   # for the person: [{"kind": "filters", "model": "AirRoutes", "type": "airport", ...}]

``TOOLS`` lists them with the JSON Schema of their arguments, as the LLM is offered
them. A tool that fails answers its error as text, so the LLM can recover.

``create_board``, ``patch_board`` and ``tell_story`` lay out Explore's boards and their stories: they answer ids and
issues, never values, and add a ``board`` block the person's Studio reads the
sources for. A new board reads in the World of the turn's ``world`` chip, else the
open board's, else the default World.
"""

import contextlib
import json
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from pydantic import TypeAdapter, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.access.identity.models import Principal
from invana.backend.ai.proposals import KIND_NAMES, block
from invana.backend.ai.propose import propose
from invana.backend.boards.boards import BoardNotFound, create_board, get_board, link_session, patch_board, tell_story
from invana.backend.boards.spec import MAX_PANELS, BoardSpec, PatchOp
from invana.backend.boards.story import Step
from invana.backend.connectors.guard import CallRecord
from invana.backend.connectors.pool import ConnectorPool
from invana.backend.connectors.sources.llm.base import ToolSpec
from invana.backend.core.config import Settings
from invana.backend.core.db import Database
from invana.backend.core.errors import InvanaError, NotFound, ValidationFailed
from invana.backend.graphdata.records import list_records
from invana.backend.graphdata.run import Acting
from invana.backend.graphs.graphs import Graph
from invana.backend.ontology.models.base import Content, EdgeTypeShape, Model, NodeTypeShape, Property, Status
from invana.backend.ontology.models.diff import diff
from invana.backend.ontology.models.hierarchy import Inherited, effective, geo_of
from invana.backend.ontology.models.store import active_version, draft_version, get_model, list_models, version_content
from invana.backend.ontology.queryplan.ir import Filter
from invana.backend.ontology.scope.scope import MASK
from invana.backend.ontology.stitches import StitchState, list_stitches
from invana.backend.policies.compiled import Reach
from invana.backend.policies.errors import FieldRefused
from invana.backend.policies.gateway import STAND_IN, Gateway
from invana.backend.policies.models import Level, StepKind, StepState

TYPES_SHOWN = 50  # a model's types listed in one answer; the rest are counted
ROWS = 20  # records find_records answers the LLM
CELL_CHARS = 500  # characters of one value find_records answers


@dataclass
class ToolRun:
    """Who a tool runs as, and what it reaches."""

    database: Database
    pool: ConnectorPool
    principal: Principal
    settings: Settings
    record: CallRecord | None
    graph_id: uuid.UUID
    session_id: uuid.UUID | None = None  # the turn a proposal belongs to; propose needs both
    turn_id: uuid.UUID | None = None
    context: list[dict[str, Any]] = field(default_factory=list)  # the turn's chips: {kind, ref, label}
    reach: Reach | None = None  # what the LLM may get; None outside a turn, where nothing is sent
    gate: Gateway | None = None  # the turn's gateway, for the queries a tool runs
    carried: dict[str, Level] = field(default_factory=dict)  # Model.Type.field → the level the LLM got it at

    def sees_model(self, model: str) -> bool:
        """Whether the LLM may know ``model`` is there: both the job and the cap cover it."""
        if self.reach is None:
            return True
        views = [self.reach.job_view, self.reach.cap_view]
        return all(v is not None and model in v.models for v in views)

    def knows(self, model: str, type_name: str, prop: str) -> bool:
        """Whether the LLM may know ``prop`` of ``model.type_name``, without counting it as carried."""
        return self.reach is None or self.reach.field(f"{model}.{type_name}", prop).level is not Level.HIDDEN

    def within(self, model: str, type_name: str) -> list[Filter] | None:
        """The Which records filters of the job and the cap for ``model.type_name``, every one holding; None: all."""
        if self.reach is None:
            return None
        found = [
            Filter(**f)
            for view in (self.reach.job_view, self.reach.cap_view)
            if view is not None
            for f in view.records.get(f"{model}.{type_name}", [])
        ]
        return found or None

    def sees(self, model: str, type_name: str, prop: str) -> bool:
        """Whether the LLM may know ``prop`` of ``model.type_name``; what it may is counted as carried."""
        if self.reach is None:
            return True
        level = self.reach.field(f"{model}.{type_name}", prop).level
        if level is Level.HIDDEN:
            return False
        self.carried[f"{model}.{type_name}.{prop}"] = level
        return True


@dataclass
class ToolResult:
    """What a tool answers: text for the LLM, blocks for the person.

    ``result`` is the tool's own words for what it came to (``12 match``), shown at the end of its step's row;
    ``rows`` the records it counted; ``connection`` the Graph's connection when it reached the database.
    """

    text: str
    blocks: list[dict[str, Any]] = field(default_factory=list)
    result: str = ""
    rows: int = 0
    connection: bool = False


def _text(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


def _property(p: Property) -> dict[str, Any]:
    out: dict[str, Any] = {"name": p.name, "range": p.range.value}
    for flag in ("key", "required", "unique", "multivalued"):
        if getattr(p, flag):
            out[flag] = True
    if p.index.value != "none":
        out["index"] = p.index.value
    return out | _standing(p)


def _standing(item: Property | NodeTypeShape | EdgeTypeShape) -> dict[str, Any]:
    """Status and tags, only when they are not the default."""
    out: dict[str, Any] = {"status": item.status.value} if item.status is not Status.APPROVED else {}
    return out | ({"tags": item.tags} if item.tags else {})


type Sees = Callable[[str, str], bool]  # (type, property) → whether the LLM may know it


def _all(_type: str, _prop: str) -> bool:
    return True


def _node(t: NodeTypeShape, content: Content, inherited: tuple[Inherited, ...], sees: Sees = _all) -> dict[str, Any]:
    """A node type as the assistant reads it: its own properties, then what it inherits and from where."""
    out: dict[str, Any] = {
        "name": t.name,
        "label": t.db_label,
        "properties": [_property(p) for p in t.properties if sees(t.name, p.name)],
    }
    parent = content.node_type(t.extends) if t.extends else None
    if parent is not None:
        out["extends"] = parent.name
    if t.abstract:
        out["abstract"] = True
    if (geo := geo_of(content, t)) is not None:
        out["geo"] = geo.model_dump()
    if shown := [i for i in inherited if sees(t.name, i.property.name)]:
        out["inherited"] = [_property(i.property) | {"from": i.source} for i in shown]
    return out | _standing(t)


def _mark(t: NodeTypeShape) -> str:
    return " (deprecated: do not use)" if t.status is Status.DEPRECATED else ""


def _types(content: Content, *, properties: bool, sees: Sees = _all) -> dict[str, Any]:
    """A version's types as the assistant reads them; a type whose every property it may not know is left out."""
    resolved = effective(content)

    def kept(name: str, props: list[Property]) -> bool:
        return not props or any([sees(name, p.name) for p in props])  # noqa: C419 — every property is counted

    visible = [t for t in content.node_types if kept(t.name, resolved[t.key].properties)]
    names = {t.key: t.name for t in visible}
    shown = visible[:TYPES_SHOWN]
    nodes: list[Any] = (
        [_node(t, content, resolved[t.key].inherited, sees) for t in shown]
        if properties
        else [  # names only: the overview
            f"{t.name}({', '.join(p.name for p in resolved[t.key].properties if sees(t.name, p.name))}){_mark(t)}"
            for t in shown
        ]
    )
    edges = [
        {"name": e.name, "type": e.db_type, "from": names.get(e.source_key), "to": names.get(e.target_key)}
        | _standing(e)
        for e in content.edge_types[:TYPES_SHOWN]
        if e.source_key in names and e.target_key in names and kept(e.name, e.properties)
    ]
    out: dict[str, Any] = {"node_types": nodes, "edge_types": edges}
    hidden = max(0, len(content.node_types) - TYPES_SHOWN) + max(0, len(content.edge_types) - TYPES_SHOWN)
    if hidden:
        out["more"] = f"{hidden} more types not listed"
    return out


async def _versions(
    session: AsyncSession, model: Model
) -> tuple[int | None, int | None, Content | None, Content | None]:
    active, draft = await active_version(session, model), await draft_version(session, model)
    return (
        active.number if active else None,
        draft.number if draft else None,
        await version_content(session, active) if active else None,
        await version_content(session, draft) if draft else None,
    )


async def _graph(session: AsyncSession, run: ToolRun) -> Graph:
    graph = await session.get(Graph, run.graph_id)
    if graph is None:
        raise NotFound("The Graph is gone.")
    return graph


async def read_global_model(run: ToolRun, _: dict[str, Any]) -> ToolResult:
    """Every model with its types (drawn as its draft when it has one), and the active stitches."""
    async with run.database.session() as session:
        graph = await _graph(session, run)
        models = []
        for model in await list_models(session, graph):
            if not run.sees_model(model.name):
                continue
            active, draft, active_content, draft_content = await _versions(session, model)
            content = draft_content or active_content
            sees = _seer(run, model.name)
            models.append(
                {
                    "model": model.name,
                    "active": active,
                    "draft": draft,
                    **(
                        _types(content, properties=False, sees=sees)
                        if content
                        else {"node_types": [], "edge_types": []}
                    ),
                }
            )
        stitches = [
            {
                "kind": s.kind.value,
                "from": f"{s.from_model}.{s.from_type}",
                "to": f"{s.to_model}.{s.to_type}",
                **({"on": f"{s.from_property} = {s.to_property}"} if s.from_property else {"type": s.name}),
            }
            for s in await list_stitches(session, graph)
            if s.state is StitchState.ACTIVE and run.sees_model(s.from_model) and run.sees_model(s.to_model)
        ]
    return ToolResult(_text({"graph": graph.name, "models": models, "stitches": stitches}))


def _seer(run: ToolRun, model: str) -> Sees:
    return lambda type_name, prop: run.sees(model, type_name, prop)


async def _model(session: AsyncSession, run: ToolRun, name: str) -> Model:
    """The model named ``name``, as not found when the LLM may not know it is there."""
    graph = await _graph(session, run)
    if not run.sees_model(name):
        raise NotFound(f"{graph.name} has no model {name!r}.")
    return await get_model(session, graph, name)


async def read_model(run: ToolRun, args: dict[str, Any]) -> ToolResult:
    """One model's types and properties, and what its draft stages against the active version."""
    async with run.database.session() as session:
        model = await _model(session, run, str(args["model"]))
        active, draft, active_content, draft_content = await _versions(session, model)
        content = draft_content or active_content or Content()
        staged = (
            [{"kind": c.kind, "where": c.where} for c in diff(active_content, draft_content)] if draft_content else []
        )
    return ToolResult(
        _text(
            {
                "model": model.name,
                "active": active,
                "draft": draft,
                **_types(content, properties=True, sees=_seer(run, model.name)),
                "staged": staged,
            }
        )
    )


async def _type(session: AsyncSession, run: ToolRun, model_name: str, type_name: str) -> tuple[Model, Content, Any]:
    model = await _model(session, run, model_name)
    _, _, active_content, draft_content = await _versions(session, model)
    content = draft_content or active_content or Content()
    found = content.node_type_named(type_name) or next((e for e in content.edge_types if e.name == type_name), None)
    if found is None or (
        found.properties and not any(run.knows(model.name, found.name, p.name) for p in found.properties)
    ):
        raise NotFound(f"{model.name} has no type {type_name}.")
    return model, content, found


async def read_type(run: ToolRun, args: dict[str, Any]) -> ToolResult:
    """A node or edge type's properties and, for a node type, how many records it holds."""
    async with run.database.session() as session:
        model, content, found = await _type(session, run, str(args["model"]), str(args["type"]))
        if not isinstance(found, NodeTypeShape):
            names = {t.key: t.name for t in content.node_types}
            return ToolResult(
                _text(
                    {
                        "edge_type": found.name,
                        "type": found.db_type,
                        "from": names.get(found.source_key),
                        "to": names.get(found.target_key),
                        "properties": [
                            _property(p) for p in found.properties if run.sees(model.name, found.name, p.name)
                        ],
                    }
                )
            )
        acting = Acting(session, run.pool, run.principal, run.settings, run.record)
        try:
            records: int | str = (
                await list_records(
                    acting,
                    await _graph(session, run),
                    model=model.name,
                    type=found.name,
                    limit=1,
                    within=run.within(model.name, found.name),
                )
            ).total
        except InvanaError as error:
            records = f"not counted: {error.detail}"
    return ToolResult(
        _text(
            {
                "node_type": found.name,
                "label": found.db_label,
                "properties": [_property(p) for p in found.properties if run.sees(model.name, found.name, p.name)],
                "records": records,
            }
        )
    )


def _filter_values(run: ToolRun, where: dict[str, str] | None) -> dict[str, str] | None:
    """``where`` with each stand-in of this conversation swapped for its value; a stand-in it never made fails."""
    if not where or run.gate is None:
        return where
    held = run.gate.stand_ins
    kinds = {t.rsplit("_", 1)[0] for t in held.values}
    for value in where.values():
        found = STAND_IN.fullmatch(value)
        if found and found.group(1) in kinds and value not in held.values:
            raise ValidationFailed(f"{value} is not a stand-in of this conversation.")
    return {k: held.swap_in(v, lambda _: True) for k, v in where.items()}


def _cell(run: ToolRun, target: str, level: Level, value: Any, key: Any) -> Any:
    """One value as the LLM gets it at ``level``: the value, its stand-in, or ``None`` when it gets none."""
    if value is None or level not in (Level.READABLE, Level.MASKED):
        return None
    if level is Level.READABLE and value != MASK:
        return value[:CELL_CHARS] + "…" if isinstance(value, str) and len(value) > CELL_CHARS else value
    if run.gate is None:
        return MASK
    if value == MASK:  # people see •••: no real value to hold, so one stand-in per record
        return run.gate.stand_ins.token(target, MASK, record=str(key))
    return run.gate.stand_ins.token(target, str(value))


async def find_records(run: ToolRun, args: dict[str, Any]) -> ToolResult:
    """How many records match, their columns, and the first ``ROWS`` at the levels the LLM gets each field; every
    match goes to the person as filters."""
    where = {str(k): str(v) for k, v in (args.get("where") or {}).items()} or None
    q = str(args["q"]) if args.get("q") else None
    async with run.database.session() as session:
        model, _, found = await _type(session, run, str(args["model"]), str(args["type"]))
        if not isinstance(found, NodeTypeShape):
            raise NotFound(f"{found.name} is an edge type; records are read on node types.")
        hidden = [k for k in where or {} if not run.knows(model.name, found.name, k)]
        if hidden and run.gate is not None:
            await run.gate.refuse(
                StepKind.QUERY,
                None,
                "find_records",
                FieldRefused(
                    f"{model.name}.{found.name}.{hidden[0]} is hidden from this agent; it cannot filter on it.",
                    side="job",
                    target=f"{model.name}.{found.name}.{hidden[0]}",
                ),
                json.dumps({"model": model.name, "type": found.name, "where": where, "q": q}, ensure_ascii=False),
            )
        real = _filter_values(run, where)
        step = await _query_step(run, model.name, found.name, list(where or {}))
        acting = Acting(session, run.pool, run.principal, run.settings, run.record)
        started = time.perf_counter()
        try:
            page = await list_records(
                acting,
                await _graph(session, run),
                model=model.name,
                type=found.name,
                where=real,
                q=q,
                limit=ROWS,
                within=run.within(model.name, found.name),
            )
        except BaseException:
            if step is not None and run.gate is not None:
                await run.gate.settle(step, StepState.FAILED, took_ms=(time.perf_counter() - started) * 1000)
            raise
        columns = [p.name for p in found.properties if run.sees(model.name, found.name, p.name)]
        levels = {
            c: run.reach.field(f"{model.name}.{found.name}", c).level if run.reach else Level.READABLE for c in columns
        }
        rows: list[dict[str, Any]] = []
        values: dict[str, Level] = {}
        stand_ins: dict[str, int] = {}
        for record in page.records:
            row: dict[str, Any] = {}
            for c in columns:
                target = f"{model.name}.{found.name}.{c}"
                cell = _cell(run, target, levels[c], record.values.get(c), record.key)
                if cell is None:
                    continue
                row[c] = cell
                values[target] = levels[c] if record.values.get(c) != MASK else Level.MASKED
                if values[target] is Level.MASKED:
                    stand_ins[target] = stand_ins.get(target, 0) + 1
            rows.append(row)
        if step is not None and run.gate is not None:
            took = (time.perf_counter() - started) * 1000
            await run.gate.settle(
                step, StepState.SENT, took_ms=took, rows=len(rows), values=values, stand_ins=stand_ins
            )
    block = {
        "kind": "filters",
        "model": model.name,
        "type": found.name,
        "where": real or {},
        "q": q,
        "total": page.total,
    }
    return ToolResult(
        _text({"total": page.total, "columns": columns, "rows": rows, "more": page.total > len(rows)}),
        [block],
        result=f"{page.total:,} match",
        rows=page.total,
        connection=True,
    )


async def _query_step(run: ToolRun, model: str, type_name: str, filtered: list[str]) -> uuid.UUID | None:
    """Write the query a tool runs as a step, with the fields it filters on at the level the LLM has them."""
    if run.gate is None or run.reach is None:
        return None
    fields = {f"{model}.{type_name}.{k}": run.reach.field(f"{model}.{type_name}", k).level for k in filtered}
    return await run.gate.open(StepKind.QUERY, None, "find_records", fields=fields, sent=f"{model}.{type_name}")


async def propose_changes(run: ToolRun, args: dict[str, Any]) -> ToolResult:
    """Save the changes the LLM suggests as a proposal the person accepts or rejects; nothing changes yet."""
    if run.session_id is None or run.turn_id is None:
        raise ValidationFailed("propose runs only inside a turn.")
    steps = args.get("steps")
    if not isinstance(steps, list):
        raise ValidationFailed("propose needs steps: a list of changes.")
    async with run.database.session() as session:
        proposal = await propose(
            session, await _graph(session, run), run.session_id, run.turn_id, str(args.get("summary") or ""), steps
        )
    shown = [{"n": s.n, "kind": s.kind, "target": s.target, "issues": s.issues} for s in proposal.steps]
    return ToolResult(
        _text({"proposal": str(proposal.id), "steps": shown, "the_person_accepts_or_rejects_each_step": True}),
        [block(proposal)],
        result=f"{len(shown)} {'step' if len(shown) == 1 else 'steps'}",
    )


def _chip(run: ToolRun, kind: str) -> str | None:
    """The ref of the turn's first ``kind`` chip."""
    return next((str(c["ref"]) for c in run.context if c.get("kind") == kind and c.get("ref")), None)


def _parsed[T](kind: type[T] | TypeAdapter[T], value: Any, name: str) -> T:
    """``value`` read as ``kind``; what does not fit is an error the LLM reads, every place at once."""
    adapter = kind if isinstance(kind, TypeAdapter) else TypeAdapter(kind)
    try:
        return adapter.validate_python(value)
    except ValidationError as error:
        where = "; ".join(f"{'.'.join(map(str, e['loc'])) or name}: {e['msg']}" for e in error.errors())
        raise ValidationFailed(f"{name} does not fit: {where}") from None


def _board_block(
    board: uuid.UUID, title: str, action: str, added: list[str], changed: list[str], removed: list[str]
) -> dict[str, Any]:
    """The turn's ``board`` block: the board, and the panels the tool added, changed and removed."""
    return {
        "kind": "board",
        "board": str(board),
        "title": title,
        "action": action,
        "added": added,
        "changed": changed,
        "removed": removed,
    }


async def create_board_tool(run: ToolRun, args: dict[str, Any]) -> ToolResult:
    """A new board in the turn's World; answers its id and its panels' ids, or the refusal with every issue."""
    spec = _parsed(BoardSpec, args["spec"], "spec")
    async with run.database.session() as session:
        graph = await _graph(session, run)
        world, opened = _chip(run, "world"), _chip(run, "board")
        if world is None and opened is not None:
            with contextlib.suppress(ValueError, BoardNotFound):  # a chip of a board gone: the default World
                world = (await get_board(session, graph, run.principal, uuid.UUID(opened))).world.name
        board = await create_board(session, graph, run.principal, title=str(args["title"]), world=world, spec=spec)
        if run.session_id:
            await link_session(session, run.principal, graph, board.id, run.session_id)
    ids = [p.id for p in board.spec.panels()]
    answer = {"board": str(board.id), "world": board.world.name, "panels": ids, "shown_to_the_person": True}
    return ToolResult(_text(answer), [_board_block(board.id, board.title, "created", ids, [], [])])


_OPS: TypeAdapter[list[PatchOp]] = TypeAdapter(list[PatchOp])
_STEPS: TypeAdapter[list[Step]] = TypeAdapter(list[Step])


async def patch_board_tool(run: ToolRun, args: dict[str, Any]) -> ToolResult:
    """Apply ops to a board, all or nothing; answers the panels added, changed and removed, or every issue."""
    ref = args.get("board") or _chip(run, "board")
    if not ref:
        raise ValidationFailed("patch_board needs board: the open board's id.")
    try:
        board_id = uuid.UUID(str(ref))
    except ValueError:
        raise ValidationFailed(f"board {ref!r} is not a board id.") from None
    ops = _parsed(_OPS, args["ops"], "ops")
    async with run.database.session() as session:
        patched = await patch_board(session, await _graph(session, run), run.principal, board_id, ops)
    delta = {"added": patched.added, "changed": patched.changed, "removed": patched.removed}
    block = _board_block(patched.board.id, patched.board.title, "patched", **delta)
    return ToolResult(_text({"board": str(board_id), **delta, "shown_to_the_person": True}), [block])


async def tell_story_tool(run: ToolRun, args: dict[str, Any]) -> ToolResult:
    """Tell the open board's story, replacing any; answers the step ids, or every issue."""
    ref = args.get("board") or _chip(run, "board")
    if not ref:
        raise ValidationFailed("tell_story needs board: the open board's id.")
    try:
        board_id = uuid.UUID(str(ref))
    except ValueError:
        raise ValidationFailed(f"board {ref!r} is not a board id.") from None
    steps = _parsed(_STEPS, args["steps"], "steps")
    async with run.database.session() as session:
        graph = await _graph(session, run)
        story = await tell_story(session, graph, run.principal, board_id, title=str(args.get("title", "")), steps=steps)
        board = await get_board(session, graph, run.principal, board_id)
    ids = [s.id for s in story.steps]
    block = {
        "kind": "story",
        "board": str(board_id),
        "title": story.title or board.title,
        "action": "told",
        "steps": ids,
    }
    return ToolResult(_text({"board": str(board_id), "steps": ids, "shown_to_the_person": True}), [block])


_STRING = {"type": "string"}
_MODEL_TYPE = {
    "type": "object",
    "properties": {"model": _STRING, "type": _STRING},
    "required": ["model", "type"],
}


@dataclass(frozen=True)
class AssistantTool:
    """One tool as the LLM is offered it, and its function."""

    spec: ToolSpec
    run: Callable[[ToolRun, dict[str, Any]], Awaitable[ToolResult]]
    writes: bool = False  # proposes or lays out something; every other tool only reads


TOOLS: dict[str, AssistantTool] = {
    t.spec.name: t
    for t in (
        AssistantTool(
            ToolSpec(
                name="read_global_model",
                description="Every model in the Graph with its node and edge types, and the stitches between models.",
                input_schema={"type": "object", "properties": {}},
            ),
            read_global_model,
        ),
        AssistantTool(
            ToolSpec(
                name="read_model",
                description="One model's node and edge types with their properties, and what its draft stages.",
                input_schema={"type": "object", "properties": {"model": _STRING}, "required": ["model"]},
            ),
            read_model,
        ),
        AssistantTool(
            ToolSpec(
                name="read_type",
                description="One node or edge type of a model: its properties and, for a node type, its record count.",
                input_schema=_MODEL_TYPE,
            ),
            read_type,
        ),
        AssistantTool(
            ToolSpec(
                name="find_records",
                description=(
                    "Find records of a node type by equal property values (where) or text (q). Answers the count, the "
                    "columns and the first 20 rows: a value you may not read comes as a stand-in (PASSENGER_NAME_1) or "
                    "not at all; filter on a stand-in as on a value. Every match is shown to the person as filters."
                ),
                input_schema={
                    "type": "object",
                    "properties": {
                        "model": _STRING,
                        "type": _STRING,
                        "where": {"type": "object", "additionalProperties": _STRING},
                        "q": _STRING,
                    },
                    "required": ["model", "type"],
                },
            ),
            find_records,
        ),
        AssistantTool(
            ToolSpec(
                name="propose",
                description=(
                    "Propose changes to models or stitches. Nothing changes until the person accepts a step. "
                    "Name models, types and properties as read_model shows them. args holds what the step sets: "
                    "node_type.add {name, label?, properties?}; edge_type.add {name, source, target, type?}; "
                    "*.change the fields to change; property.add {name, range?, key?, required?, index?}; "
                    "stitch.declare {kind: anchor|relationship, from_model, from_type, to_model, to_type, "
                    "from_property?, to_property?, type?}."
                ),
                input_schema={
                    "type": "object",
                    "properties": {
                        "summary": _STRING,
                        "steps": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "kind": {"type": "string", "enum": list(KIND_NAMES)},
                                    "model": _STRING,
                                    "type": _STRING,
                                    "property": _STRING,
                                    "args": {"type": "object"},
                                },
                                "required": ["kind"],
                            },
                        },
                    },
                    "required": ["summary", "steps"],
                },
            ),
            propose_changes,
            writes=True,
        ),
        AssistantTool(
            ToolSpec(
                name="create_board",
                description=(
                    "Lay out a new board in Explore for a question on a new topic, or when asked. The engine fills "
                    "every panel and shows it to the person; you get ids, never values. spec: {rows: [{panels, "
                    "fill?, height?}]}; a panel: {id (a slug, unique), kind, title, source?, options?}. kind canvas, "
                    "table, record or map reads source {kind: 'plan', plan: a QueryPlan without world: {start: {type: "
                    "'Model.type', where?}, steps?, limit?}}; kind metric, ranked, bars or timeseries reads source "
                    "{kind: 'aggregate', plan, group_by?: {at, property, bucket?: day|week|month|year}, measures: "
                    "[{name, fn: count|sum|avg|min|max, at?, property?}] (up to 4), order?: {by, desc}, limit?}: "
                    "metric no group_by, ranked a group_by property ordered by a measure, bars a group_by, "
                    "timeseries a date bucket; kind narrative reads nothing, options {text}, whose numbers are "
                    "references to an aggregate panel, {panel#n.measure} or {panel#n.group} (never a number "
                    "written out). A map places nodes by their type's geo, so offer one only when every type its "
                    "plan answers declares geo (read_model shows it). Up to "
                    f"{MAX_PANELS} panels. The board reads in the person's World."
                ),
                input_schema={
                    "type": "object",
                    "properties": {"title": _STRING, "spec": {"type": "object"}},
                    "required": ["title", "spec"],
                },
            ),
            create_board_tool,
            writes=True,
        ),
        AssistantTool(
            ToolSpec(
                name="patch_board",
                description=(
                    "Change the open board for a follow-up. ops apply in order, all or nothing: {op: 'add', panel, "
                    "row?, after?}; {op: 'change', panel: id, title?, source?, options?}; {op: 'remove', panel: id}. "
                    "Answers the panel ids added, changed and removed, or every issue; you get no values."
                ),
                input_schema={
                    "type": "object",
                    "properties": {"board": _STRING, "ops": {"type": "array", "items": {"type": "object"}}},
                    "required": ["ops"],
                },
            ),
            patch_board_tool,
            writes=True,
        ),
        AssistantTool(
            ToolSpec(
                name="tell_story",
                description=(
                    "Tell the open board's story when asked ('tell me the story'): a read-only walk, replacing any "
                    "earlier one. steps (1 to 12): {id (a slug, unique), caption, panel (an id), focus?: {rows: "
                    "[positions]}, camera?: 'fit'|'focus'}. A caption's numbers are references, {panel#n.measure} "
                    "or {panel#n.group}, never a number written out. focus lights records by position, 1-based in "
                    "the order the panel's source answers them (up to 25); you never see ids or values. camera "
                    "('fit' all of it, 'focus' the records lit, which needs a focus) is for canvas and map panels. "
                    "Answers the step ids, or every issue."
                ),
                input_schema={
                    "type": "object",
                    "properties": {
                        "board": _STRING,
                        "title": _STRING,
                        "steps": {"type": "array", "items": {"type": "object"}},
                    },
                    "required": ["steps"],
                },
            ),
            tell_story_tool,
            writes=True,
        ),
    )
}


async def run_tool(run: ToolRun, name: str, args: dict[str, Any]) -> ToolResult:
    """Run the tool ``name``; an unknown tool or a bad argument is an error the LLM reads."""
    tool = TOOLS.get(name)
    if tool is None:
        raise NotFound(f"There is no tool {name}; the tools are {', '.join(TOOLS)}.")
    try:
        return await tool.run(run, args)
    except KeyError as missing:
        raise ValidationFailed(f"{name} needs the argument {missing}.") from None
