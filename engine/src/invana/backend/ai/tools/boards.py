"""``boards``: ``create_board``, ``patch_board`` and ``tell_story`` lay out Explore's boards and their stories.

They answer ids and issues, never values, and add a ``board`` or ``story`` block the person's Studio reads the
sources for. A new board reads in the World of the turn's ``world`` chip, else the open board's, else the default
World::

    result = await call(run, "create_board", {"title": "Ports", "spec": {"rows": [...]}})
    result.blocks   # [{"kind": "board", "board": "…", "action": "created", "added": ["ports"], ...}]
"""

import contextlib
import uuid
from typing import Any

from pydantic import BaseModel, TypeAdapter, ValidationError

from invana.backend.ai.tools.registry import Text, ToolResult, ToolRun, as_json, graph_of, in_graph, skill, tool
from invana.backend.boards.boards import BoardNotFound, create_board, get_board, link_session, patch_board, tell_story
from invana.backend.boards.spec import MAX_PANELS, AddOp, AggregateSource, BoardSpec, ChangeOp, PatchOp, Source
from invana.backend.boards.story import Step
from invana.backend.core.errors import ValidationFailed
from invana.backend.policies.errors import FieldRefused
from invana.backend.policies.models import StepKind

BOARDS = skill("boards", "Lay out boards")

_OPS: TypeAdapter[list[PatchOp]] = TypeAdapter(list[PatchOp])
_STEPS: TypeAdapter[list[Step]] = TypeAdapter(list[Step])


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


def _board_id(run: ToolRun, ref: str | None, name: str) -> uuid.UUID:
    """The board a tool changes: ``ref``, else the turn's open board."""
    ref = ref or _chip(run, "board")
    if not ref:
        raise ValidationFailed(f"{name} needs board: the open board's id.")
    try:
        return uuid.UUID(ref)
    except ValueError:
        raise ValidationFailed(f"board {ref!r} is not a board id.") from None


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


class CreateBoard(BaseModel):
    title: Text
    spec: dict[str, Any]


def _named(source: Source) -> list[tuple[str, str]]:
    """Each (``Model.Type``, property) a source names: its plan's filters, and an aggregate's group and measures."""
    plan = source.plan
    found = [(plan.start.type, f.property) for f in plan.start.where]
    for s in plan.steps:
        found += [(s.to, f.property) for f in s.where] + [(s.via, f.property) for f in s.edge_where]
    if isinstance(source, AggregateSource):
        types = [plan.start.type, *(s.to for s in plan.steps)]
        at = [(source.group_by.at, source.group_by.property)] if source.group_by else []
        at += [(m.at, m.property) for m in source.measures if m.property]
        found += [(types[i], name) for i, name in at if 0 <= i < len(types)]
    return found


async def _known(run: ToolRun, tool_name: str, sources: list[Source]) -> None:
    """Refuse ``tool_name`` ``access.field`` when a source names a field the agent may not know: Hidden or Sealed."""
    if run.reach is None:
        return
    for type_name, prop in (n for s in sources for n in _named(s)):
        model, _, name = type_name.partition(".")
        if run.knows(model, name, prop):
            continue
        side = run.reach.field(type_name, prop).limited_by
        refused = FieldRefused(
            f"{type_name}.{prop} is hidden from this agent; a board it lays out cannot read it.",
            **run.reach.blame("cap" if side == "cap" else "job"),
            target=f"{type_name}.{prop}",
        )
        if run.gate is None:
            raise refused
        await run.gate.refuse(StepKind.TOOL, None, tool_name, refused, f"{type_name}.{prop}")


@tool(
    "create_board",
    BOARDS,
    "Lay out a new board in Explore for a question on a new topic, or when asked. The engine fills every panel and "
    "shows it to the person; you get ids, never values. spec: {rows: [{panels, fill?, height?}]}; a panel: {id (a "
    "slug, unique), kind, title, source?, options?}. kind canvas, table, record or map reads source {kind: 'plan', "
    "plan: a QueryPlan without world: {start: {type: 'Model.type', where?}, steps?, limit?}}; kind metric, ranked, "
    "bars or timeseries reads source {kind: 'aggregate', plan, group_by?: {at, property, bucket?: "
    "day|week|month|year}, measures: [{name, fn: count|sum|avg|min|max, at?, property?}] (up to 4), order?: {by, "
    "desc}, limit?}: metric no group_by, ranked a group_by property ordered by a measure, bars a group_by, "
    "timeseries a date bucket; kind narrative reads nothing, options {text}, whose numbers are references to an "
    "aggregate panel, {panel#n.measure} or {panel#n.group} (never a number written out). A map places nodes by their "
    "type's geo, so offer one only when every type its plan answers declares geo (read_model shows it). Up to "
    f"{MAX_PANELS} panels. The board reads in the person's World.",
    writes=True,
    narrow=in_graph,
)
async def create_board_tool(run: ToolRun, args: CreateBoard) -> ToolResult:
    """A new board in the turn's World; answers its id and its panels' ids, or the refusal with every issue."""
    spec = _parsed(BoardSpec, args.spec, "spec")
    await _known(run, "create_board", [p.source for p in spec.panels() if p.source is not None])
    async with run.database.session() as session:
        graph = await graph_of(session, run)
        world, opened = _chip(run, "world"), _chip(run, "board")
        if world is None and opened is not None:
            with contextlib.suppress(ValueError, BoardNotFound):  # a chip of a board gone: the default World
                world = (await get_board(session, graph, run.principal, uuid.UUID(opened))).world.name
        board = await create_board(session, graph, run.principal, title=args.title, world=world, spec=spec)
        if run.session_id:
            await link_session(session, run.principal, graph, board.id, run.session_id)
    ids = [p.id for p in board.spec.panels()]
    answer = {"board": str(board.id), "world": board.world.name, "panels": ids, "shown_to_the_person": True}
    return ToolResult(as_json(answer), [_board_block(board.id, board.title, "created", ids, [], [])])


class PatchBoard(BaseModel):
    board: Text | None = None
    ops: list[dict[str, Any]]


@tool(
    "patch_board",
    BOARDS,
    "Change the open board for a follow-up. ops apply in order, all or nothing: {op: 'add', panel, row?, after?}; "
    "{op: 'change', panel: id, title?, source?, options?}; {op: 'remove', panel: id}. Answers the panel ids added, "
    "changed and removed, or every issue; you get no values.",
    writes=True,
    narrow=in_graph,
)
async def patch_board_tool(run: ToolRun, args: PatchBoard) -> ToolResult:
    """Apply ops to a board, all or nothing; answers the panels added, changed and removed, or every issue."""
    board_id = _board_id(run, args.board, "patch_board")
    ops = _parsed(_OPS, args.ops, "ops")
    sources = [o.panel.source if isinstance(o, AddOp) else o.source for o in ops if isinstance(o, AddOp | ChangeOp)]
    await _known(run, "patch_board", [s for s in sources if s is not None])
    async with run.database.session() as session:
        patched = await patch_board(session, await graph_of(session, run), run.principal, board_id, ops)
    delta = {"added": patched.added, "changed": patched.changed, "removed": patched.removed}
    block = _board_block(patched.board.id, patched.board.title, "patched", **delta)
    return ToolResult(as_json({"board": str(board_id), **delta, "shown_to_the_person": True}), [block])


class TellStory(BaseModel):
    board: Text | None = None
    title: Text = ""
    steps: list[dict[str, Any]]


@tool(
    "tell_story",
    BOARDS,
    "Tell the open board's story when asked ('tell me the story'): a read-only walk, replacing any earlier one. "
    "steps (1 to 12): {id (a slug, unique), caption, panel (an id), focus?: {rows: [positions]}, camera?: "
    "'fit'|'focus'}. A caption's numbers are references, {panel#n.measure} or {panel#n.group}, never a number "
    "written out. focus lights records by position, 1-based in the order the panel's source answers them (up to "
    "25); you never see ids or values. camera ('fit' all of it, 'focus' the records lit, which needs a focus) is for "
    "canvas and map panels. Answers the step ids, or every issue.",
    writes=True,
    narrow=in_graph,
)
async def tell_story_tool(run: ToolRun, args: TellStory) -> ToolResult:
    """Tell the open board's story, replacing any; answers the step ids, or every issue."""
    board_id = _board_id(run, args.board, "tell_story")
    steps = _parsed(_STEPS, args.steps, "steps")
    async with run.database.session() as session:
        graph = await graph_of(session, run)
        story = await tell_story(session, graph, run.principal, board_id, title=args.title, steps=steps)
        board = await get_board(session, graph, run.principal, board_id)
    ids = [s.id for s in story.steps]
    block = {
        "kind": "story",
        "board": str(board_id),
        "title": story.title or board.title,
        "action": "told",
        "steps": ids,
    }
    return ToolResult(as_json({"board": str(board_id), "steps": ids, "shown_to_the_person": True}), [block])
