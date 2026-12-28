"""``graph.read``: the person's Graphs, and a Graph's models, types and records, read as the person.

Every tool reads through the SDK as the person, so their role, the connections' tool switches and the default World
apply under it. What a tool answers the LLM is the schema and counts, and a record's values only at the levels the
run's reach gives; the rows a read finds go to the person as a ``filters`` block::

    result = await call(run, "find_records", {"model": "AirRoutes", "type": "airport", "q": "Dub"})
    result.text     # {"total": 3, "columns": ["code", "name", ...], "rows": [...], "more": false}
    result.blocks   # [{"kind": "filters", "model": "AirRoutes", "type": "airport", ...}]

On a session with no Graph (Access, Agents) each tool but ``list_graphs`` takes ``graph``, the Graph's name.
``opening`` is the Graph as Explore's and Model's prompts start with it.
"""

import json
import time
import uuid
from collections.abc import Callable
from dataclasses import replace
from typing import Any

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.ai.tools.registry import (
    OnGraph,
    Text,
    ToolResult,
    ToolRun,
    as_json,
    graph_of,
    on_graph,
    skill,
    tool,
)
from invana.backend.core.errors import InvanaError, NotFound, ValidationFailed
from invana.backend.graphdata.records import list_records
from invana.backend.graphdata.run import Acting
from invana.backend.graphs.graphs import list_graphs
from invana.backend.ontology.models.base import Content, EdgeTypeShape, Model, NodeTypeShape, Property, Status
from invana.backend.ontology.models.diff import diff
from invana.backend.ontology.models.hierarchy import Inherited, effective, geo_of
from invana.backend.ontology.models.store import active_version, draft_version, get_model, list_models, version_content
from invana.backend.ontology.stitches import StitchState, list_stitches
from invana.backend.policies.errors import FieldRefused
from invana.backend.policies.gateway import STAND_IN
from invana.backend.policies.models import Level, StepKind, StepState

GRAPH_READ = skill("graph.read", "Read Graphs")

TYPES_SHOWN = 50  # a model's types listed in one answer; the rest are counted
ROWS = 20  # records find_records answers the LLM
CELL_CHARS = 500  # characters of one value find_records answers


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


def _seer(run: ToolRun, model: str) -> Sees:
    return lambda type_name, prop: run.sees(model, type_name, prop)


async def _model(session: AsyncSession, run: ToolRun, tool_name: str, name: str, graph_name: str | None) -> Model:
    """The model named ``name``, as not found when the LLM may not know it is there, and then recorded as hidden."""
    graph = await graph_of(session, run, graph_name)
    if not run.sees_model(name):
        await run.hide(tool_name, name)
        raise NotFound(f"{graph.name} has no model {name!r}.")
    return await get_model(session, graph, name)


async def _hide_types(run: ToolRun, tool_name: str, model: str, content: Content) -> None:
    """Record each type of ``model`` whose every property is kept from the LLM, as the answer leaves it out."""
    for t in [*content.node_types, *content.edge_types]:
        if t.properties and not any(run.knows(model, t.name, p.name) for p in t.properties):
            await run.hide(tool_name, model, t.name, t.properties[0].name)


class NoArguments(BaseModel):  # a tool that takes none
    pass


@tool("list_graphs", GRAPH_READ, "The person's Graphs by name, with what each holds.", exposed=True)
async def read_graphs(run: ToolRun, _: NoArguments) -> ToolResult:
    """The person's Graphs: each one's name and description."""
    async with run.database.session() as session:
        graphs = await list_graphs(session, run.principal.user_id)
    found = [{"name": g.name} | ({"description": g.description} if g.description else {}) for g in graphs]
    return ToolResult(as_json({"graphs": found}), result=f"{len(found)} Graphs")


@tool(
    "read_global_model",
    GRAPH_READ,
    "Every model in the Graph with its node and edge types, and the stitches between models.",
    narrow=on_graph,
    exposed=True,
)
async def read_global_model(run: ToolRun, args: OnGraph) -> ToolResult:
    """Every model with its types (drawn as its draft when it has one), and the active stitches."""
    async with run.database.session() as session:
        graph = await graph_of(session, run, args.graph)
        models = []
        for model in await list_models(session, graph):
            if not run.sees_model(model.name):
                await run.hide("read_global_model", model.name)
                continue
            active, draft, active_content, draft_content = await _versions(session, model)
            content = draft_content or active_content
            if content:
                await _hide_types(run, "read_global_model", model.name, content)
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
    return ToolResult(as_json({"graph": graph.name, "models": models, "stitches": stitches}))


class ModelName(OnGraph):
    model: Text


@tool(
    "read_model",
    GRAPH_READ,
    "One model's node and edge types with their properties, and what its draft stages.",
    narrow=on_graph,
    exposed=True,
)
async def read_model(run: ToolRun, args: ModelName) -> ToolResult:
    """One model's types and properties, and what its draft stages against the active version."""
    async with run.database.session() as session:
        model = await _model(session, run, "read_model", args.model, args.graph)
        active, draft, active_content, draft_content = await _versions(session, model)
        content = draft_content or active_content or Content()
        await _hide_types(run, "read_model", model.name, content)
        staged = (
            [{"kind": c.kind, "where": c.where} for c in diff(active_content, draft_content)] if draft_content else []
        )
    return ToolResult(
        as_json(
            {
                "model": model.name,
                "active": active,
                "draft": draft,
                **_types(content, properties=True, sees=_seer(run, model.name)),
                "staged": staged,
            }
        )
    )


async def _type(
    session: AsyncSession, run: ToolRun, tool_name: str, model_name: str, type_name: str, graph_name: str | None
) -> tuple[Model, Content, Any]:
    model = await _model(session, run, tool_name, model_name, graph_name)
    _, _, active_content, draft_content = await _versions(session, model)
    content = draft_content or active_content or Content()
    found = content.node_type_named(type_name) or next((e for e in content.edge_types if e.name == type_name), None)
    if found is None:
        raise NotFound(f"{model.name} has no type {type_name}.")
    if found.properties and not any(run.knows(model.name, found.name, p.name) for p in found.properties):
        await run.hide(tool_name, model.name, found.name, found.properties[0].name)
        raise NotFound(f"{model.name} has no type {type_name}.")
    return model, content, found


class ModelType(OnGraph):
    model: Text
    type: Text


@tool(
    "read_type",
    GRAPH_READ,
    "One node or edge type of a model: its properties and, for a node type, its record count.",
    narrow=on_graph,
    exposed=True,
)
async def read_type(run: ToolRun, args: ModelType) -> ToolResult:
    """A node or edge type's properties and, for a node type, how many records it holds."""
    async with run.database.session() as session:
        model, content, found = await _type(session, run, "read_type", args.model, args.type, args.graph)
        if not isinstance(found, NodeTypeShape):
            names = {t.key: t.name for t in content.node_types}
            return ToolResult(
                as_json(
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
        within = await run.within("read_type", model.name, found.name)
        try:
            records: int | str = (
                await list_records(
                    acting,
                    await graph_of(session, run),
                    model=model.name,
                    type=found.name,
                    limit=1,
                    within=within,
                )
            ).total
        except InvanaError as error:
            records = f"not counted: {error.detail}"
    return ToolResult(
        as_json(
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


def _cell(run: ToolRun, target: str, level: Level, value: Any) -> Any:
    """One value as the LLM gets it at ``level``: the value, its stand-in, or ``None`` when it gets none."""
    if value is None or level not in (Level.READABLE, Level.MASKED):
        return None
    if level is Level.READABLE:
        return value[:CELL_CHARS] + "…" if isinstance(value, str) and len(value) > CELL_CHARS else value
    if run.gate is None:  # no session to hold a stand-in: the LLM gets nothing
        return None
    return run.gate.stand_ins.token(target, str(value))


def _values_of(cell: Any) -> list[str]:
    """The values in ``cell`` as text, each on its own: a list's one by one, a cut one without its ``…``. A yes or no
    is none: on its own it tells nothing of the field."""
    if isinstance(cell, dict):
        cell = list(cell.values())
    if isinstance(cell, list | tuple | set):
        return [v for c in cell for v in _values_of(c)]
    return [] if cell is None or isinstance(cell, bool) else [str(cell).removesuffix("…")]


class FindRecords(OnGraph):
    model: Text
    type: Text
    where: dict[str, Text] | None = None
    q: Text | None = None


@tool(
    "find_records",
    GRAPH_READ,
    "Find records of a node type by equal property values (where) or text (q). Answers the count, the columns and "
    "the first 20 rows: a value you may not read comes as a stand-in (PASSENGER_NAME_1) or not at all; filter on a "
    "stand-in as on a value. Every match is shown to the person as filters.",
    narrow=on_graph,
    exposed=True,
)
async def find_records(run: ToolRun, args: FindRecords) -> ToolResult:
    """How many records match, their columns, and the first ``ROWS`` at the levels the LLM gets each field; every
    match goes to the person as filters."""
    where = args.where or None
    q = args.q or None
    async with run.database.session() as session:
        model, _, found = await _type(session, run, "find_records", args.model, args.type, args.graph)
        if not isinstance(found, NodeTypeShape):
            raise NotFound(f"{found.name} is an edge type; records are read on node types.")
        hidden = [k for k in where or {} if not run.knows(model.name, found.name, k)]
        if hidden and run.gate is not None and run.reach is not None:
            side = run.reach.field(f"{model.name}.{found.name}", hidden[0]).limited_by
            await run.gate.refuse(
                StepKind.QUERY,
                None,
                "find_records",
                FieldRefused(
                    f"{model.name}.{found.name}.{hidden[0]} is hidden from this agent; it cannot filter on it.",
                    **run.reach.blame("cap" if side == "cap" else "job"),
                    target=f"{model.name}.{found.name}.{hidden[0]}",
                ),
                json.dumps({"model": model.name, "type": found.name, "where": where, "q": q}, ensure_ascii=False),
            )
        real = _filter_values(run, where)
        within = await run.within("find_records", model.name, found.name)
        step = await _query_step(run, model.name, found.name, list(where or {}))
        acting = Acting(session, run.pool, run.principal, run.settings, run.record)
        started = time.perf_counter()
        try:
            page = await list_records(
                acting,
                await graph_of(session, run),
                model=model.name,
                type=found.name,
                where=real,
                q=q,
                limit=ROWS,
                within=within,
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
        readable: dict[str, list[str]] = {}
        for record in page.records:
            row: dict[str, Any] = {}
            for c in columns:
                target = f"{model.name}.{found.name}.{c}"
                cell = _cell(run, target, levels[c], record.values.get(c))
                if cell is None:
                    continue
                row[c] = cell
                values[target] = levels[c]
                if values[target] is Level.MASKED:
                    stand_ins[target] = stand_ins.get(target, 0) + 1
                else:
                    readable.setdefault(target, []).extend(_values_of(cell))
            rows.append(row)
        if step is not None and run.gate is not None:
            took = (time.perf_counter() - started) * 1000
            await run.gate.settle(
                step,
                StepState.SENT,
                took_ms=took,
                rows=len(rows),
                values=values,
                stand_ins=stand_ins,
                readable=readable,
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
        as_json({"total": page.total, "columns": columns, "rows": rows, "more": page.total > len(rows)}),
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


async def opening(run: ToolRun) -> str:
    """The Graph as Explore's and Model's prompts start with it: its models by type name (each drawn as its draft
    when it has one) and the stitches between them."""
    quiet = replace(run, gate=None, hidden=[])  # what it hides is the session's banner, not a step of this turn
    overview = json.loads((await read_global_model(quiet, OnGraph())).text)
    lines = [f"Graph: {overview['graph']}"]
    for m in overview["models"]:
        state = f"v{m['active']} active" if m.get("active") else "not published"
        if m.get("draft"):
            state += f", v{m['draft']} draft"
        lines.append(f"- {m['model']} ({state}): {', '.join(m.get('node_types', [])) or 'no types yet'}")
        if m.get("more"):
            lines.append(f"  {m['more']}")
    lines += [f"- stitch {s['kind']}: {s['from']} → {s['to']}" for s in overview["stitches"]]
    return "\n".join(lines)
