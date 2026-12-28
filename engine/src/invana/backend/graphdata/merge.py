"""Merge: records of one node type folded into one survivor, as a load of its own (``how`` ``merge``).

The survivor keeps its key; per property, ``keep`` names the record whose value
it takes (the survivor's by default, else the first merged record that has one).
Every edge of an edge type the pinned version declares on the type moves to the
survivor; one the survivor already has, or one that would join the survivor to
itself, is dropped. Where a database holds several edges of a type between two of the
records, each moves but those with the values of one the survivor has. An edge of any
other type refuses the merge::

    load = await merge_records(acting, graph, model="Air", type="Airport", into="BER", from_=["SXF"])
    preview = await preview_merge(acting, load)    # values after, edges moved and dropped; nothing written
    load = await run_merge(acting, load)           # running; wait_load settles it

It writes in three steps, each logged as it goes: the edges made on the survivor,
then the merged records removed with every edge on them, then the survivor's
values. The log holds every value of what was removed, so Undo makes it again.
"""

import asyncio
import json
import uuid
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from itertools import count
from typing import Any, Literal

from pydantic import BaseModel

from invana.backend.access.identity.models import Principal
from invana.backend.access.record.recorder import AccessAction, AccessContext, add_governance_event
from invana.backend.connectors.guard import CallRecord, Guarded
from invana.backend.connectors.pool import ConnectorPool
from invana.backend.connectors.sources.graph.base import EdgeCount, EdgeRow, NodeUpdate
from invana.backend.connectors.sources.graph.tools import CREATE_RECORDS, DELETE_RECORDS, UPDATE_RECORDS
from invana.backend.connectors.tools import Tool, feature
from invana.backend.core.config import Settings
from invana.backend.core.db import utcnow
from invana.backend.graphdata.check import ValueRefused, read_value
from invana.backend.graphdata.errors import (
    HandNodeOnly,
    MappingInvalid,
    MergeNotFound,
    MergeOtherEdges,
    MergeSameRecord,
    MergeTooMany,
    NoActiveVersion,
)
from invana.backend.graphdata.features import MERGE_RECORDS
from invana.backend.graphdata.loads import (
    How,
    Load,
    LoadChange,
    LoadRecord,
    LoadState,
    RecordKind,
    TypeKind,
    edge_key,
    model_name,
)
from invana.backend.graphdata.run import (
    Acting,
    Into,
    add_load_day,
    add_step,
    check_conformance,
    draft_only,
    guarded_graph,
    into,
    pinned,
    start,
    type_named,
)
from invana.backend.graphs.graphs import Graph
from invana.backend.ontology.models.base import Content, EdgeTypeShape, ModelVersion, is_provenance
from invana.backend.ontology.models.store import active_version, get_model, version_view

MERGE_MAX = 9  # records merged into one at a time
STAMP_SOURCE = "Merged"


class MergeValue(BaseModel):
    """One property of the survivor after the merge."""

    property: str
    value: Any
    taken_from: Any  # the key of the record whose value it is
    changed: bool  # differs from the survivor's value now


class MergeEdges(BaseModel):
    """One declared edge type's edges on the merged records, in one direction: moved to the survivor, or dropped."""

    type: str  # the edge type's name
    direction: Literal["out", "in"]  # out: the merged records are their source
    other: str  # the node type at their other end
    moved: int  # made again on the survivor
    dropped: int  # duplicates and self-loops
    duplicates: int  # dropped: the survivor has the edge, or another merged record brings it too
    self_loops: int  # dropped: it would join the survivor to itself


class MergePreview(BaseModel):
    """What a merge would do; nothing is written."""

    into: Any
    merged: int  # records removed into the survivor
    values: list[MergeValue]
    values_changed: int
    edges_moved: int  # made again on the survivor
    edges_dropped: int  # the survivor had them, or they would join it to itself
    edges: list[MergeEdges]  # per declared edge type and direction
    other_edges: list[EdgeCount]  # edges of types the model does not declare; any refuses the merge


@dataclass
class EdgeMove:
    """One edge type's edges on the merged records: all removed with them, some made again on the survivor."""

    type_key: uuid.UUID
    it: Into
    removed: list[EdgeRow] = field(default_factory=list)
    made: list[EdgeRow] = field(default_factory=list)


@dataclass
class MergePlan:
    """What a merge would write, read against the graph now."""

    it: Into
    into: Any
    from_: list[Any]
    survivor: dict[str, Any]  # its stored values
    merged: dict[Any, dict[str, Any]]  # key → stored values
    changes: dict[str, tuple[Any, Any]]  # property → (before, after)
    values: list[MergeValue]
    edges: list[EdgeMove]
    dropped: int
    by_type: list[MergeEdges]
    other: list[EdgeCount]

    def preview(self) -> MergePreview:
        return MergePreview(
            into=self.into,
            merged=len(self.merged),
            values=self.values,
            values_changed=len(self.changes),
            edges_moved=sum(len(e.made) for e in self.edges),
            edges_dropped=self.dropped,
            edges=self.by_type,
            other_edges=self.other,
        )

    def needed(self) -> list[Tool]:
        made = any(e.made for e in self.edges)
        return [UPDATE_RECORDS, DELETE_RECORDS, *([CREATE_RECORDS] if made else [])]


# ── making the draft ──


async def merge_records(
    acting: Acting,
    graph: Graph,
    *,
    model: str,
    type: str,  # the API's word
    into: Any,
    from_: list[Any],
    keep: dict[str, Any] | None = None,
    note: str | None = None,
) -> Load:
    """A draft that merges the records ``from_`` into ``into``, all of one node type; ``how`` ``merge``."""
    session = acting.session
    found = await get_model(session, graph, model)
    active = await active_version(session, found)
    if active is None:
        raise NoActiveVersion(f"{found.name} has no active version.")
    content = await version_view(session, active)
    type_key = type_named(content, type)
    it = into_node(content, type_key, type)
    if not from_ or len(from_) > MERGE_MAX:
        raise MergeTooMany(f"Merge 1 to {MERGE_MAX} records into one at a time.")
    named = [str(into), *(str(k) for k in from_)]
    if len(set(named)) != len(named):
        raise MergeSameRecord("Name each record once, and the survivor apart from the records merged into it.")
    keep = keep or {}
    unknown = sorted(n for n in keep if it.target.property(n) is None)
    if unknown:
        raise MappingInvalid(f"{it.target.name} declares no property {', '.join(unknown)}.")
    strangers = sorted({str(k) for k in keep.values()} - set(named))
    if strangers:
        raise MappingInvalid(f"keep names {', '.join(strangers)}, which is not merged here.")
    load = Load(
        graph_id=graph.id,
        model_id=found.id,
        version_id=active.id,
        type_key=type_key,
        type_kind=TypeKind.NODE,
        how=How.MERGE,
        source=f"Merged {', '.join(str(k) for k in from_)} into {into}",
        input={"into": into, "from": list(from_), "keep": keep},
        note=note.strip() or None if note else None,
        rows=len(named),
        columns=[],
        mapping={},
        created_by=acting.principal.user_id,
        steps=[],
    )
    graph_ = await guarded_graph(acting, graph.id)
    await feature(MERGE_RECORDS)(_plan)(graph_, content, type_key, load.input)  # every record exists
    add_step(load, "received", load.source)
    session.add(load)
    await session.flush()
    return load


def into_node(content: Content, type_key: uuid.UUID, name: str) -> Into:
    """The node type a merge folds records of; an edge type is refused."""
    it = into(content, type_key)
    if it.target.kind is not TypeKind.NODE:
        raise HandNodeOnly(f"{name} is an edge type; a merge folds node records.")
    return it


# ── the plan ──


def _typed(it: Into, raw: Any) -> Any:
    key = it.target.key
    assert key is not None
    try:
        return read_value(key, raw)
    except ValueRefused as refused:
        raise MergeNotFound(f"{raw} is not a key of {it.target.name}: {refused.message}.") from refused


async def _plan(graph: Guarded, content: Content, type_key: uuid.UUID, given: dict[str, Any]) -> MergePlan:
    """Read the records and their edges, and decide the survivor's values and which edges move or drop."""
    it = into_node(content, type_key, "The type")
    assert it.key is not None
    survivor_key = _typed(it, given["into"])
    from_ = [_typed(it, k) for k in given["from"]]
    stored = await graph.values_by_keys(it.name, it.key, [survivor_key, *from_])
    missing = [str(k) for k in [survivor_key, *from_] if k not in stored]
    if missing:
        raise MergeNotFound(f"No {it.target.name} record has the key {', '.join(missing)}.")
    survivor = stored[survivor_key]
    keep = {name: _typed(it, k) for name, k in (given.get("keep") or {}).items()}
    changes: dict[str, tuple[Any, Any]] = {}
    values: list[MergeValue] = []
    for prop in it.target.properties:
        if prop.key:
            continue
        if prop.name in keep:
            source = keep[prop.name]
        else:
            held = [k for k in [survivor_key, *from_] if stored[k].get(prop.db_key) is not None]
            source = held[0] if held else survivor_key
        after, before = stored[source].get(prop.db_key), survivor.get(prop.db_key)
        if after != before:
            changes[prop.name] = (before, after)
        values.append(MergeValue(property=prop.name, value=after, taken_from=source, changed=after != before))
    edges, dropped, by_type = await _edges(graph, content, type_key, survivor_key, from_)
    return MergePlan(
        it=it,
        into=survivor_key,
        from_=from_,
        survivor=survivor,
        merged={k: stored[k] for k in from_},
        changes=changes,
        values=values,
        edges=edges,
        dropped=dropped,
        by_type=by_type,
        other=await _other_edges(graph, content, it, type_key, from_),
    )


async def _edges(
    graph: Guarded, content: Content, type_key: uuid.UUID, survivor: Any, from_: list[Any]
) -> tuple[list[EdgeMove], int, list[MergeEdges]]:
    """Per declared edge type on the type, the merged records' edges, those made again on the survivor, and the
    count of each outcome per type and direction."""
    moves, dropped, by_type, merged = [], 0, [], set(from_)
    node_names = {t.key: t.name for t in content.node_types}
    for edge_type in content.edge_types:
        at_source, at_target = edge_type.source_key == type_key, edge_type.target_key == type_key
        if not (at_source or at_target):
            continue
        it = into(content, edge_type.key)
        assert it.source is not None and it.to is not None
        removed = await graph.edges_on(it.name, it.source, it.to, from_, "source") if at_source else []
        if at_target:  # an edge between two merged records is on both sides, and read once
            into_ = await graph.edges_on(it.name, it.source, it.to, from_, "target")
            removed += [row for row in into_ if not (at_source and row.source in merged)]
        move = EdgeMove(edge_type.key, it, removed=removed)
        tally: dict[str, Counter[str]] = {"out": Counter(), "in": Counter()}
        wanted: dict[tuple[Any, Any], list[tuple[EdgeRow, str]]] = {}  # the survivor's pair → edges, directions
        for row in move.removed:
            direction = "out" if at_source and row.source in merged else "in"
            s = survivor if at_source and row.source in merged else row.source
            t = survivor if at_target and row.target in merged else row.target
            if (s, t) == (survivor, survivor):
                tally[direction]["self_loops"] += 1
            else:
                wanted.setdefault((s, t), []).append((row, direction))
        held = await graph.edges_by_ends(it.name, it.source, it.to, list(wanted))
        for (s, t), found in wanted.items():
            moved = _moved([row for row, _ in found], held.get((s, t), []))
            for (row, direction), moves_ in zip(found, moved, strict=True):
                tally[direction]["moved" if moves_ else "duplicates"] += 1
                if moves_:
                    move.made.append(EdgeRow(source=s, target=t, values=_own(row.values)))
        dropped += sum(counts["self_loops"] + counts["duplicates"] for counts in tally.values())
        if move.removed:
            moves.append(move)
        by_type.extend(_outcomes(edge_type, tally, node_names))
    return moves, dropped, by_type


def _own(values: dict[str, Any]) -> dict[str, Any]:
    """An edge's values without its stamp."""
    return {k: v for k, v in values.items() if not is_provenance(k)}


def _moved(rows: list[EdgeRow], held: list[dict[str, Any]]) -> list[bool]:
    """Whether each of ``rows``, the merged records' edges to one record, is made on the survivor, which has ``held``.

    One edge to a record says the two are joined, so the survivor needs one: its own, else the first. Several say
    more than that, so each is made but those equal in every value to one the survivor has by then.
    """
    ends = Counter((row.source, row.target) for row in rows)
    if len(held) < 2 and max(ends.values()) < 2:
        return [not held and i == 0 for i in range(len(rows))]

    def text(values: dict[str, Any]) -> str:
        return json.dumps(_own(values), sort_keys=True, default=str)

    has = Counter(text(values) for values in held)
    of: dict[tuple[Any, Any], Counter[str]] = {}  # per merged record, the edges of its own seen so far
    moved = []
    for row in rows:
        seen = of.setdefault((row.source, row.target), Counter())
        seen[text(row.values)] += 1
        moved.append(seen[text(row.values)] > has[text(row.values)])
        has[text(row.values)] += moved[-1]
    return moved


def _outcomes(
    edge_type: EdgeTypeShape, tally: dict[str, Counter[str]], node_names: dict[uuid.UUID, str]
) -> list[MergeEdges]:
    """An edge type's counted outcomes, a row per direction that had edges."""
    return [
        MergeEdges(
            type=edge_type.name,
            direction=direction,  # type: ignore[arg-type]
            other=node_names.get(edge_type.target_key if direction == "out" else edge_type.source_key, "?"),
            moved=counts["moved"],
            dropped=counts["duplicates"] + counts["self_loops"],
            duplicates=counts["duplicates"],
            self_loops=counts["self_loops"],
        )
        for direction, counts in tally.items()
        if counts
    ]


async def _other_edges(
    graph: Guarded, content: Content, it: Into, type_key: uuid.UUID, from_: list[Any]
) -> list[EdgeCount]:
    """The merged records' edges of a type, direction or far label the pinned version does not declare."""
    assert it.key is not None
    labels = {n.key: n.db_label for n in content.node_types}
    declared = {(e.db_type, "out", labels[e.target_key]) for e in content.edge_types if e.source_key == type_key}
    declared |= {(e.db_type, "in", labels[e.source_key]) for e in content.edge_types if e.target_key == type_key}
    other: dict[tuple[str, str, str], int] = {}
    for key in from_:
        for c in await graph.edge_counts(it.name, it.key, key):
            if (c.type, c.direction, c.other) not in declared:
                other[(c.type, c.direction, c.other)] = other.get((c.type, c.direction, c.other), 0) + c.count
    return [EdgeCount(type=t, direction=d, other=o, count=n) for (t, d, o), n in sorted(other.items())]  # type: ignore[arg-type]


# ── preview and run ──


async def _ready(acting: Acting, load: Load) -> tuple[Content, Guarded]:
    draft_only(load)
    await pinned(acting.session, load)  # refused when the model was published since
    version = await acting.session.get(ModelVersion, load.version_id)
    assert version is not None
    return await version_view(acting.session, version), await guarded_graph(acting, load.graph_id)


async def _checked(graph: Guarded, content: Content, load: Load) -> MergePreview:
    plan = await _plan(graph, content, load.type_key, load.input or {})
    preview = plan.preview()
    if not plan.other:
        graph.require(*plan.needed())
    return preview


async def preview_merge(acting: Acting, load: Load) -> MergePreview:
    """What the merge would do, read against the graph now, nothing written; kept on the load.

    The record tools it would call are asked for, unless edges of other types refuse it anyway.
    """
    content, graph = await _ready(acting, load)
    preview = await feature(MERGE_RECORDS)(_checked)(graph, content, load)
    load.preview = preview.model_dump(mode="json")
    add_step(load, "checked", f"{preview.merged} merged, {preview.edges_moved} edges moved")
    await acting.session.flush()
    return preview


async def run_merge(acting: Acting, load: Load) -> Load:
    """Start the merge; returns at once, ``running``. Refused (``merge.other_edges``) before anything is written."""
    preview = await preview_merge(acting, load)
    if preview.other_edges:
        named = ", ".join(f"{c.count} {c.type} {c.direction} ({c.other})" for c in preview.other_edges)
        raise MergeOtherEdges(f"The records merged in have edges the model does not declare on the type: {named}.")
    principal, record, pool, settings = acting.principal, acting.record, acting.pool, acting.settings
    return await start(acting, load, lambda: _run(load.id, principal, record, pool, settings))


@dataclass
class MergeTally:
    updated: int = 0
    values_changed: int = 0
    merged: int = 0
    edges_moved: int = 0
    edges_dropped: int = 0


async def _run(
    load_id: uuid.UUID, principal: Principal, record: CallRecord | None, pool: ConnectorPool, settings: Settings
) -> None:
    """Merge, then settle: ``written``, or ``failed`` with what it wrote logged."""
    tally = MergeTally()
    try:
        async with pool.database.session() as session:
            acting = Acting(session, pool, principal, settings, record)
            load = await session.get(Load, load_id)
            assert load is not None
            model, number, _ = await pinned(session, load)
            version = await session.get(ModelVersion, load.version_id)
            assert version is not None
            content = await version_view(session, version)
            graph = await guarded_graph(acting, load.graph_id)
            stamp = {
                "_inv_model_id": str(model.id),
                "_inv_version": number,
                "_inv_load_id": str(load.id),
                "_inv_source": STAMP_SOURCE,
                "_inv_row": 1,
            }
            given = load.input or {}
        await feature(MERGE_RECORDS)(_write)(pool, load_id, graph, content, given, stamp, tally)
        await check_conformance(pool, principal, record, settings, load_id)  # before settling, so it reads current
        await _settle(pool, load_id, tally, None)
    except asyncio.CancelledError:
        await _settle(pool, load_id, tally, "interrupted")
        raise
    except Exception as error:  # every failure ends the merge, with its reason
        await _settle(pool, load_id, tally, str(error) or type(error).__name__)


async def _write(
    pool: ConnectorPool,
    load_id: uuid.UUID,
    graph: Guarded,
    content: Content,
    given: dict[str, Any],
    stamp: dict[str, Any],
    tally: MergeTally,
) -> None:
    """Read the plan again, then write it: edges made, merged records removed, the survivor's values."""
    async with pool.database.session() as session:
        load = await session.get(Load, load_id)
        assert load is not None
        plan = await _plan(graph, content, load.type_key, given)
        if plan.other:
            raise MergeOtherEdges("The records merged in have gained edges the model does not declare.")
        graph.require(*plan.needed())
        it = plan.it
        assert it.key is not None
        stamp = {**stamp, "_inv_written_at": utcnow().isoformat()}

        number = count(1)  # with the load, what tells one edge it made from another
        for move in plan.edges:  # 1 · the edges made again on the survivor
            assert move.it.source is not None and move.it.to is not None
            for row in move.made:
                row.values |= {**stamp, "_inv_row": next(number)}
            missing = await graph.create_edges(move.it.name, move.it.source, move.it.to, move.made)
            made = [r for r in move.made if (r.source, r.target) not in {(m.source, m.target) for m in missing}]
            session.add_all(_logged_edges(load, move, made, RecordKind.CREATED))
            tally.edges_moved += len(made)
        await session.commit()

        for move in plan.edges:  # 2 · the merged records removed, every edge on them with them
            session.add_all(_logged_edges(load, move, move.removed, RecordKind.REMOVED))
        await graph.delete_nodes(it.name, it.key, plan.from_)
        session.add_all(_logged_nodes(load, it, plan.merged))
        await session.commit()
        tally.merged = len(plan.merged)
        tally.edges_dropped = plan.dropped

        cleared = [_db(it, n) for n, (_, after) in plan.changes.items() if after is None]  # 3 · the survivor
        update = {_db(it, n): after for n, (_, after) in plan.changes.items() if after is not None} | stamp
        await graph.update_nodes(it.name, it.key, [NodeUpdate(key=plan.into, set=update, unset=cleared)])
        common = _common(load, load.type_key, str(plan.into))
        before = {k: v for k, v in plan.survivor.items() if is_provenance(k)}
        session.add(LoadRecord(**common, key=plan.into, kind=RecordKind.UPDATED, stamp_before=before))
        session.add_all(LoadChange(**common, property=n, before=b, after=a) for n, (b, a) in plan.changes.items())
        await session.commit()
        tally.updated, tally.values_changed = 1, len(plan.changes)


def _db(it: Into, name: str) -> str:
    prop = it.target.property(name)
    assert prop is not None
    return prop.db_key


def _named(it: Into, stored: dict[str, Any]) -> dict[str, Any]:
    """Stored values by property name, ``_inv_*`` left out; an undeclared key keeps its own name, so Undo puts
    it back."""
    names = {p.db_key: p.name for p in it.target.properties}
    return {names.get(k, k): v for k, v in stored.items() if not is_provenance(k)}


def _common(load: Load, type_key: uuid.UUID, record_key: str) -> dict[str, Any]:
    return {"load_id": load.id, "graph_id": load.graph_id, "type_key": type_key, "record_key": record_key}


def _logged_edges(load: Load, move: EdgeMove, rows: list[EdgeRow], kind: RecordKind) -> Iterable[Any]:
    """Each edge under ``from→to``; several between two records are numbered, ``from→to (2)``, side by side."""
    pairs: dict[tuple[Any, Any], list[EdgeRow]] = {}
    for row in rows:
        pairs.setdefault((row.source, row.target), []).append(row)
    for row, number in ((r, n if len(found) > 1 else None) for found in pairs.values() for n, r in enumerate(found, 1)):
        common = _common(load, move.type_key, edge_key(row.source, row.target, number))
        removed = kind is RecordKind.REMOVED
        stamp = {k: v for k, v in row.values.items() if is_provenance(k)} if removed else None
        yield LoadRecord(**common, key=[row.source, row.target], kind=kind, stamp_before=stamp)
        for name, value in _named(move.it, row.values).items():
            before, after = (value, None) if removed else (None, value)
            yield LoadChange(**common, property=name, before=before, after=after)


def _logged_nodes(load: Load, it: Into, merged: dict[Any, dict[str, Any]]) -> Iterable[Any]:
    for key, stored in merged.items():
        common = _common(load, load.type_key, str(key))
        stamp = {k: v for k, v in stored.items() if is_provenance(k)}
        yield LoadRecord(**common, key=key, kind=RecordKind.REMOVED, stamp_before=stamp)
        for name, value in _named(it, stored).items():
            yield LoadChange(**common, property=name, before=value, after=None)


async def _settle(pool: ConnectorPool, load_id: uuid.UUID, tally: MergeTally, error: str | None) -> None:
    async with pool.database.session() as session:
        load = await session.get(Load, load_id)
        if load is None:
            return
        load.updated, load.values_changed = tally.updated, tally.values_changed
        load.merged, load.edges_moved, load.edges_dropped = tally.merged, tally.edges_moved, tally.edges_dropped
        load.progress = load.rows or 0
        if error is not None:
            load.state, load.error = LoadState.FAILED, error
            add_step(load, "written", f"stopped: {error}")
        else:
            load.state = LoadState.WRITTEN
            add_step(load, "written", f"{tally.merged} merged, {tally.edges_moved} edges moved")
        add_step(load, "counted", f"{tally.edges_dropped} edges dropped, {tally.values_changed} values changed")
        load.finished_at = utcnow()
        await add_load_day(session, load)
        await add_governance_event(
            session,
            AccessAction.LOAD_SETTLED,
            AccessContext(method="TASK", path=f"/api/loads/{load.id}", request_id=f"load-{load.id}"),
            graph_id=load.graph_id,
            user_id=load.created_by,
            model_id=load.model_id,
            detail={
                "load": str(load.id),
                "model": await model_name(session, load),
                "source": load.source,
                "state": load.state.value,
                "merged": load.merged,
                "updated": load.updated,
            },
        )
