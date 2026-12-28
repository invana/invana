"""Undoing a load: a load of its own that removes what another created, puts back what it changed, and makes
again what it removed.

An undo reads the load's log record by record, newest first, against what the
graph holds now, and changes only what is still the load's own::

    preview = await preview_undo(acting, load)      # removed, edges_removed, remade, restored, kept
    undo = await undo_load(acting, load)            # the undo load, running; wait_load(acting, undo) to settle

| Logged | Undo does |
|---|---|
| a record the load created | deletes it, with every edge on it, while each value still equals what the load wrote |
| a value the load changed | puts back the value before, while the stored value still equals what the load wrote |
| a record or edge the load removed (a merge) | makes it again with its logged values, while its place is free |
| the stamp | puts back the ``_inv_*`` it had, while the record is still stamped by the load and no value was kept |

Anything changed since (a later load, a fix, a write outside Invana) is kept and
counted in ``kept``; a record already gone, already back, or a value already back,
is skipped, so a failed undo can be run again. Each logged record is read as its
own type, as the load's pinned version names it; newest first, a merge's survivor
gets its values back before the records merged into it are made again, and those
before their edges. What the undo removed, restored and made is logged as its own.

Where a database holds several edges of a type between two nodes, the load's own are told by its stamp, and the rest
are left alone; a value that cannot be told to be one edge's is kept.
"""

import asyncio
import uuid
from collections import defaultdict
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from itertools import groupby, takewhile
from typing import Any

from pydantic import BaseModel
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.access.identity.models import Principal
from invana.backend.access.record.recorder import AccessAction, AccessContext, add_governance_event
from invana.backend.connectors.guard import CallRecord, Guarded
from invana.backend.connectors.pool import ConnectorPool
from invana.backend.connectors.sources.graph.base import EdgeRow, End, NodeUpdate
from invana.backend.connectors.sources.graph.tools import CREATE_RECORDS, DELETE_RECORDS, UPDATE_RECORDS
from invana.backend.connectors.tools import Tool, feature, granted
from invana.backend.core.config import Settings
from invana.backend.core.db import utcnow
from invana.backend.graphdata.errors import AlreadyUndone, NotUndoable
from invana.backend.graphdata.features import UNDO_LOAD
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
from invana.backend.graphdata.run import Acting, Into, add_step, guarded_graph, into, start
from invana.backend.ontology.models.base import ModelVersion, is_provenance
from invana.backend.ontology.models.store import version_view

UNDONE = (RecordKind.CREATED, RecordKind.UPDATED, RecordKind.REMOVED)  # what a load logs that an undo reverses


class UndoPreview(BaseModel):
    """What an undo would do; nothing changes."""

    removed: int  # records the load created, deleted
    edges_removed: int  # edges on them, deleted with them
    remade: int  # records and edges the load removed, made again
    restored: int  # values put back
    kept: int  # values changed since, left as they are


@dataclass
class Remove:
    """A record the load created, still as it wrote it: deleted, its values logged."""

    record: LoadRecord
    values: list[tuple[str, Any]]  # property, value now
    stamped: tuple[str, int] | None = None  # which edge, by its stamp (``EdgeRow.stamped``)


@dataclass
class Restore:
    """A record the load changed: the values and stamp to put back."""

    record: LoadRecord
    set: dict[str, Any]  # database key → value
    unset: list[str]  # database keys the record did not have
    values: list[tuple[str, Any, Any]]  # property, value now, value put back
    stamp_now: dict[str, Any]
    stamped: tuple[str, int] | None = None


@dataclass
class Remake:
    """A record or an edge the load removed: made again with its logged values and stamp."""

    record: LoadRecord
    values: list[tuple[str, Any]]  # property, value put back
    stored: dict[str, Any]  # database key → value, the stamp among them


@dataclass
class UndoPlan:
    """What one run of a load's records, all of one type and kind, would undo."""

    removes: list[Remove] = field(default_factory=list)
    restores: list[Restore] = field(default_factory=list)
    remakes: list[Remake] = field(default_factory=list)
    kept: int = 0


@dataclass
class UndoTally:
    """What an undo did, batch by batch."""

    records: int = 0
    removed: int = 0
    edges_removed: int = 0
    remade: int = 0
    restored: int = 0
    restores: int = 0  # records restored, a stamp alone among them: what asks for update_records
    kept: int = 0


async def _undoable(session: AsyncSession, load: Load) -> None:
    if load.how is How.UNDO or load.state in (LoadState.DRAFT, LoadState.RUNNING):
        raise NotUndoable(f"A load that is {load.how if load.how is How.UNDO else load.state} cannot be undone.")
    taken = await session.scalar(
        select(Load.id).where(
            Load.undo_of == load.id, Load.state.in_([LoadState.RUNNING, LoadState.WRITTEN, LoadState.PARTLY])
        )
    )
    if load.state is LoadState.UNDONE or taken is not None:
        raise AlreadyUndone("This load is undone, or being undone.")


async def _types(session: AsyncSession, load: Load) -> Callable[[uuid.UUID], Into]:
    """Each logged record's type, as the load's own version names it, where it wrote."""
    version = await session.get(ModelVersion, load.version_id)
    assert version is not None
    content = await version_view(session, version)
    found: dict[uuid.UUID, Into] = {}

    def of(type_key: uuid.UUID) -> Into:
        if type_key not in found:
            found[type_key] = into(content, type_key)
        return found[type_key]

    return of


async def _records(session: AsyncSession, load_id: uuid.UUID, before: int | None, limit: int) -> list[LoadRecord]:
    """The records the load created, updated or removed, newest first, before the log row ``before``.

    Several edges between two records come together, over ``limit`` if they must, so each is told from the others.
    """
    query = select(LoadRecord).where(LoadRecord.load_id == load_id, LoadRecord.kind.in_(UNDONE))
    if before is not None:
        query = query.where(LoadRecord.id < before)
    query = query.order_by(LoadRecord.id.desc())
    records = list(await session.scalars(query.limit(limit)))
    while records and _several(records[-1]):
        last = records[-1]
        more = list(await session.scalars(query.where(LoadRecord.id < last.id).limit(limit)))
        same = list(takewhile(lambda r, of=_group(last): _group(r) == of, more))
        records += same
        if len(same) < limit:
            break
    return records


def _several(record: LoadRecord) -> bool:
    """Whether the load made or removed several edges between the record's two ends."""
    return isinstance(record.key, list) and record.record_key != edge_key(*record.key)


def _group(record: LoadRecord) -> tuple[Any, ...]:
    return record.type_key, record.kind, record.key


def _runs(records: list[LoadRecord]) -> Iterator[list[LoadRecord]]:
    """The records in runs of one type and kind, in the order given."""
    for _, run in groupby(records, key=lambda r: (r.type_key, r.kind)):
        yield list(run)


async def plan_undo(
    session: AsyncSession, graph: Guarded, it: Into, load_id: uuid.UUID, records: list[LoadRecord]
) -> UndoPlan:
    """Read what the graph holds now for ``records`` (one type, one kind), and decide what to undo and keep."""
    plan = UndoPlan()
    logged: dict[str, list[LoadChange]] = defaultdict(list)
    for change in await session.scalars(
        select(LoadChange).where(
            LoadChange.load_id == load_id,
            LoadChange.type_key == records[0].type_key,
            LoadChange.record_key.in_([r.record_key for r in records]),
        )
    ):
        logged[change.record_key].append(change)
    ends: tuple[set[Any], set[Any]] | None = None
    now: dict[Any, dict[str, Any]] = {}
    edges: dict[Any, list[dict[str, Any]]] = {}
    if it.target.kind is TypeKind.NODE:
        assert it.key is not None
        now = await graph.values_by_keys(it.name, it.key, [r.key for r in records])
    else:
        assert it.source is not None and it.to is not None
        edges = await graph.edges_by_ends(it.name, it.source, it.to, [tuple(r.key) for r in records])
        if records[0].kind is RecordKind.REMOVED:
            ends = await _ends_held(graph, it.source, it.to, records)

    def db(name: str) -> str:
        prop = it.target.property(name)
        return prop.db_key if prop else name  # a property since dropped is still stored under its name

    for record in records:
        changes = logged[record.record_key]
        if it.target.kind is TypeKind.NODE:
            stored, unsure = now.get(record.key), False
        else:
            stored, unsure = _edge_of(record, changes, edges.get(tuple(record.key), []), db, load_id)
        if unsure:
            plan.kept += len(changes)
            continue
        _decide(plan, record, changes, stored, ends, db, load_id)
    return plan


def _decide(
    plan: UndoPlan,
    record: LoadRecord,
    changes: list[LoadChange],
    stored: dict[str, Any] | None,
    ends: tuple[set[Any], set[Any]] | None,
    db: Callable[[str], str],
    load_id: uuid.UUID,
) -> None:
    """Add to ``plan`` what undoes ``record``, given what the graph holds of it now, or count what is kept."""
    if record.kind is RecordKind.REMOVED:
        remake = _remake_of(record, changes, stored, ends, db)
        if remake is not None:
            plan.remakes.append(remake)
        elif _taken(record, changes, stored, ends, db):
            plan.kept += len(changes)
    elif stored is None:
        pass  # gone already
    elif record.kind is RecordKind.CREATED:
        since = sum(1 for c in changes if stored.get(db(c.property)) != c.after)
        plan.kept += since
        if not since:
            plan.removes.append(
                Remove(record, [(c.property, stored.get(db(c.property))) for c in changes], _stamped(stored))
            )
    else:
        restore, kept = _restore_of(record, changes, stored, db, load_id)
        plan.kept += kept
        if restore is not None:
            restore.stamped = _stamped(stored)
            plan.restores.append(restore)


async def _ends_held(graph: Guarded, source: End, target: End, records: list[LoadRecord]) -> tuple[set[Any], set[Any]]:
    """The key values the graph holds, of the edges' two ends."""
    sources = await graph.values_by_keys(source.label, source.key, list({r.key[0] for r in records}))
    targets = await graph.values_by_keys(target.label, target.key, list({r.key[1] for r in records}))
    return set(sources), set(targets)


def _edge_of(
    record: LoadRecord,
    changes: list[LoadChange],
    held: list[dict[str, Any]],
    db: Callable[[str], str],
    load_id: uuid.UUID,
) -> tuple[dict[str, Any] | None, bool]:
    """The edge ``record`` is about, of those ``held`` between its ends now, and whether it could be any of several.

    One edge told to be a record's is taken off ``held``, so the next record is another's.
    """
    if record.kind is RecordKind.REMOVED:
        was = _was(record, changes, db)
        if was in held:
            held.remove(was)
            return was, False
        return (held[0] if held and not _several(record) else None), False
    if len(held) == 1 and not _several(record):
        return held[0], False
    own = [e for e in held if e.get("_inv_load_id") == str(load_id)]
    if record.kind is RecordKind.UPDATED:
        return (own[0], False) if len(own) == 1 else (None, bool(own))
    if not own:
        return None, False
    found = min(own, key=lambda e: sum(e.get(db(c.property)) != c.after for c in changes))
    if all(found.get(db(c.property)) == c.after for c in changes):
        held.remove(found)
    return found, False


def _stamped(stored: dict[str, Any]) -> tuple[str, int] | None:
    load, row = stored.get("_inv_load_id"), stored.get("_inv_row")
    return None if load is None or row is None else (load, row)


def _was(record: LoadRecord, changes: list[LoadChange], db: Callable[[str], str]) -> dict[str, Any]:
    """What a removed record held, its stamp included."""
    return {db(c.property): c.before for c in changes} | (record.stamp_before or {})


def _taken(
    record: LoadRecord,
    changes: list[LoadChange],
    stored: dict[str, Any] | None,
    ends: tuple[set[Any], set[Any]] | None,
    db: Callable[[str], str],
) -> bool:
    """Whether a removed record's place is taken: another record holds its key, or an edge's end is gone."""
    if stored is not None:
        return any(stored.get(db(c.property)) != c.before for c in changes)  # equal: already back
    return ends is not None and (record.key[0] not in ends[0] or record.key[1] not in ends[1])


def _remake_of(
    record: LoadRecord,
    changes: list[LoadChange],
    stored: dict[str, Any] | None,
    ends: tuple[set[Any], set[Any]] | None,
    db: Callable[[str], str],
) -> Remake | None:
    """A removed record to make again, or ``None`` when it is back already or its place is taken."""
    if stored is not None or _taken(record, changes, stored, ends, db):
        return None
    values = [(c.property, c.before) for c in changes]
    return Remake(record, values, _was(record, changes, db))


def _restore_of(
    record: LoadRecord,
    changes: list[LoadChange],
    stored: dict[str, Any],
    db: Callable[[str], str],
    load_id: uuid.UUID,
) -> tuple[Restore | None, int]:
    """What to put back on one record the load changed, and how many of its values were changed since."""
    restore = Restore(record, {}, [], [], {k: v for k, v in stored.items() if is_provenance(k)})
    kept = 0
    for c in changes:
        value = stored.get(db(c.property))
        if value == c.after:
            if c.before is None:
                restore.unset.append(db(c.property))
            else:
                restore.set[db(c.property)] = c.before
            restore.values.append((c.property, value, c.before))
        elif value != c.before:
            kept += 1
    if not restore.values and stored.get("_inv_load_id") != str(load_id):
        return None, kept
    if not kept and stored.get("_inv_load_id") == str(load_id):
        before = record.stamp_before or {}
        restore.set.update(before)
        restore.unset += [k for k in restore.stamp_now if k not in before]
    if not restore.set and not restore.unset:
        return None, kept
    return restore, kept


def _needed(removed: int, restored: int, remade: int) -> list[Tool]:
    counts = ((DELETE_RECORDS, removed), (UPDATE_RECORDS, restored), (CREATE_RECORDS, remade))
    return [t for t, n in counts if n]


@feature(UNDO_LOAD)
async def _previewed(acting: Acting, load: Load, types: Callable[[uuid.UUID], Into], graph: Guarded) -> UndoPreview:
    counts, before = UndoTally(), None
    while records := await _records(acting.session, load.id, before, acting.settings.load_batch):
        for run in _runs(records):
            it = types(run[0].type_key)
            plan = await plan_undo(acting.session, graph, it, load.id, run)
            counts.removed += len(plan.removes)
            counts.remade += len(plan.remakes)
            counts.restored += sum(len(r.values) for r in plan.restores)
            counts.restores += len(plan.restores)
            counts.kept += plan.kept
            if plan.removes and it.target.kind is TypeKind.NODE:
                assert it.key is not None
                counts.edges_removed += await graph.count_edges(it.name, it.key, [r.record.key for r in plan.removes])
        before = records[-1].id
    preview = UndoPreview(
        removed=counts.removed,
        edges_removed=counts.edges_removed,
        remade=counts.remade,
        restored=counts.restored,
        kept=counts.kept,
    )
    graph.require(*_needed(counts.removed, counts.restores, counts.remade))
    return preview


async def preview_undo(acting: Acting, load: Load) -> UndoPreview:
    """What undoing ``load`` would do, read against the graph now; the tools it needs are asked for."""
    await _undoable(acting.session, load)
    types = await _types(acting.session, load)
    return await _previewed(acting, load, types, await guarded_graph(acting, load.graph_id))


async def undo_load(acting: Acting, load: Load) -> Load:
    """Start undoing ``load``: the undo load, ``running``; ``load.busy`` while another load into the type runs."""
    await _undoable(acting.session, load)
    types = await _types(acting.session, load)
    preview = await _previewed(acting, load, types, await guarded_graph(acting, load.graph_id))
    undo = Load(
        graph_id=load.graph_id,
        model_id=load.model_id,
        version_id=load.version_id,
        type_key=load.type_key,
        type_kind=load.type_kind,
        how=How.UNDO,
        source=f"undo of {load.source}",
        undo_of=load.id,
        created_by=acting.principal.user_id,
        preview=preview.model_dump(),
        columns=[],
        mapping={},
        steps=[],
    )
    acting.session.add(undo)
    await acting.session.flush()
    add_step(undo, "received", f"undo of {load.source}")
    principal, record, pool, settings = acting.principal, acting.record, acting.pool, acting.settings
    undo_id, load_id = undo.id, load.id
    return await start(acting, undo, lambda: _run(undo_id, load_id, principal, record, pool, settings))


async def _run(
    undo_id: uuid.UUID,
    load_id: uuid.UUID,
    principal: Principal,
    record: CallRecord | None,
    pool: ConnectorPool,
    settings: Settings,
) -> None:
    """Undo, then settle: the undo ``written`` and the load ``undone``, or the undo ``failed``."""
    counts = UndoTally()
    try:
        async with pool.database.session() as session:
            acting = Acting(session, pool, principal, settings, record)
            undo = await session.get(Load, undo_id)
            load = await session.get(Load, load_id)
            assert undo is not None and load is not None
            types = await _types(session, load)
            graph = await guarded_graph(acting, load.graph_id)
            preview = undo.preview or {}
        await _undo(pool, undo_id, load_id, types, graph, settings.load_batch, preview, counts)
        await _settle(pool, undo_id, load_id, counts, None)
    except asyncio.CancelledError:
        await _settle(pool, undo_id, load_id, counts, "interrupted")
        raise
    except Exception as error:  # every failure ends the undo, with its reason
        await _settle(pool, undo_id, load_id, counts, str(error) or type(error).__name__)


@feature(UNDO_LOAD)
async def _undo(
    pool: ConnectorPool,
    undo_id: uuid.UUID,
    load_id: uuid.UUID,
    types: Callable[[uuid.UUID], Into],
    graph: Guarded,
    batch: int,
    preview: dict[str, Any],
    counts: UndoTally,
) -> None:
    graph.require(*_needed(preview.get("removed", 0), preview.get("restored", 0), preview.get("remade", 0)))
    before = None
    while True:
        async with pool.database.session() as session:
            records = await _records(session, load_id, before, batch)
            if not records:
                return
            undo = await session.get(Load, undo_id)
            assert undo is not None
            for run in _runs(records):
                it = types(run[0].type_key)
                plan = await plan_undo(session, graph, it, load_id, run)
                needed = _needed(len(plan.removes), len(plan.restores), len(plan.remakes))
                lacking = [t for t in needed if t not in granted.get()]
                if lacking:
                    graph.require(*lacking)  # the graph changed since the preview; refused if the role lacks it
                if plan.removes:
                    counts.edges_removed += await _remove(graph, it, plan.removes)
                    session.add_all(_logged_removes(undo, plan.removes))
                    await session.commit()
                    counts.removed += len(plan.removes)
                restored = await _restore(graph, it, plan.restores)
                session.add_all(_logged_restores(undo, restored))
                remade = await _remake(graph, it, plan.remakes)
                session.add_all(_logged_remakes(undo, remade))
                await session.commit()
                counts.restored += sum(len(r.values) for r in restored)
                counts.remade += len(remade)
                counts.kept += plan.kept
            counts.records += len(records)
            await session.execute(update(Load).where(Load.id == undo_id).values(progress=counts.records))
            await session.commit()
            before = records[-1].id


async def _remove(graph: Guarded, it: Into, removes: list[Remove]) -> int:
    """Delete the records; how many edges went with them."""
    if it.target.kind is TypeKind.NODE:
        assert it.key is not None
        return (await graph.delete_nodes(it.name, it.key, [r.record.key for r in removes])).edges
    assert it.source is not None and it.to is not None
    rows = [EdgeRow(source=r.record.key[0], target=r.record.key[1], stamped=r.stamped) for r in removes]
    await graph.delete_edges(it.name, it.source, it.to, rows)
    return 0


async def _restore(graph: Guarded, it: Into, restores: list[Restore]) -> list[Restore]:
    """Put the values and stamps back; the restores done (a record gone since it was read is not)."""
    if not restores:
        return []
    if it.target.kind is TypeKind.NODE:
        assert it.key is not None
        rows = [NodeUpdate(key=r.record.key, set=r.set, unset=r.unset) for r in restores]
        missing = set(await graph.update_nodes(it.name, it.key, rows))
        return [r for r in restores if r.record.key not in missing]
    assert it.source is not None and it.to is not None
    edges = [
        EdgeRow(source=r.record.key[0], target=r.record.key[1], set=r.set, unset=r.unset, stamped=r.stamped)
        for r in restores
    ]
    gone = {(e.source, e.target) for e in await graph.update_edges(it.name, it.source, it.to, edges)}
    return [r for r in restores if tuple(r.record.key) not in gone]


async def _remake(graph: Guarded, it: Into, remakes: list[Remake]) -> list[Remake]:
    """Make the removed records or edges again; the ones made (an edge whose end went meanwhile is not)."""
    if not remakes:
        return []
    if it.target.kind is TypeKind.NODE:
        await graph.create_nodes(it.name, [r.stored for r in remakes])
        return remakes
    assert it.source is not None and it.to is not None
    rows = [EdgeRow(source=r.record.key[0], target=r.record.key[1], values=r.stored) for r in remakes]
    missing = {(e.source, e.target) for e in await graph.create_edges(it.name, it.source, it.to, rows)}
    return [r for r in remakes if tuple(r.record.key) not in missing]


def _common(undo: Load, record: LoadRecord) -> dict[str, Any]:
    return {
        "load_id": undo.id,
        "graph_id": undo.graph_id,
        "type_key": record.type_key,
        "record_key": record.record_key,
    }


def _logged_removes(undo: Load, removes: list[Remove]) -> list[LoadRecord | LoadChange]:
    logged: list[LoadRecord | LoadChange] = []
    for r in removes:
        common = _common(undo, r.record)
        logged.append(LoadRecord(**common, key=r.record.key, kind=RecordKind.REMOVED, stamp_before=None))
        logged += [LoadChange(**common, property=name, before=value, after=None) for name, value in r.values]
    return logged


def _logged_restores(undo: Load, restores: list[Restore]) -> list[LoadRecord | LoadChange]:
    logged: list[LoadRecord | LoadChange] = []
    for r in restores:
        common = _common(undo, r.record)
        logged.append(LoadRecord(**common, key=r.record.key, kind=RecordKind.RESTORED, stamp_before=r.stamp_now))
        logged += [LoadChange(**common, property=name, before=now, after=back) for name, now, back in r.values]
    return logged


def _logged_remakes(undo: Load, remakes: list[Remake]) -> list[LoadRecord | LoadChange]:
    logged: list[LoadRecord | LoadChange] = []
    for r in remakes:
        common = _common(undo, r.record)
        logged.append(LoadRecord(**common, key=r.record.key, kind=RecordKind.CREATED, stamp_before=None))
        logged += [LoadChange(**common, property=name, before=None, after=value) for name, value in r.values]
    return logged


async def _settle(
    pool: ConnectorPool, undo_id: uuid.UUID, load_id: uuid.UUID, counts: UndoTally, error: str | None
) -> None:
    """Store what the undo did and end it; the load is ``undone`` only when the undo was."""
    async with pool.database.session() as session:
        undo = await session.get(Load, undo_id)
        if undo is None:
            return
        undo.rows = undo.progress = counts.records
        undo.removed, undo.restored, undo.kept = counts.removed, counts.restored, counts.kept
        undo.created = counts.remade  # an undo's records and edges made again
        if error is not None:
            undo.state, undo.error = LoadState.FAILED, error
            add_step(undo, "written", f"stopped: {error}")
        else:
            undo.state = LoadState.WRITTEN
            done = f"{counts.removed} removed, {counts.remade} made again, {counts.restored} restored"
            add_step(undo, "written", done)
            load = await session.get(Load, load_id)
            if load is not None:
                load.state = LoadState.UNDONE
        add_step(undo, "counted", f"{counts.edges_removed} edges removed with them, {counts.kept} values kept")
        undo.finished_at = utcnow()
        await add_governance_event(
            session,
            AccessAction.LOAD_UNDONE,
            AccessContext(method="TASK", path=f"/api/loads/{undo.id}", request_id=f"load-{undo.id}"),
            graph_id=undo.graph_id,
            user_id=undo.created_by,
            model_id=undo.model_id,
            detail={
                "load": str(load_id),
                "undo": str(undo.id),
                "model": await model_name(session, undo),
                "state": undo.state.value,
                "removed": undo.removed,
                "restored": undo.restored,
            },
        )
