"""Undoing a load: a load of its own that removes what another created and puts back what it changed.

An undo reads the load's log record by record, against what the graph holds now,
and changes only what is still the load's own::

    preview = await preview_undo(acting, load)      # removed, edges_removed, restored, kept; nothing changes
    undo = await undo_load(acting, load)            # the undo load, running; wait_load(acting, undo) to settle

| Logged | Undo does |
|---|---|
| a record the load created | deletes it, with every edge on it, while each value still equals what the load wrote |
| a value the load changed | puts back the value before, while the stored value still equals what the load wrote |
| the stamp | puts back the ``_inv_*`` it had, while the record is still stamped by the load and no value was kept |

Anything changed since (a later load, a fix, a write outside Invana) is kept and
counted in ``kept``; a record already gone, or a value already back, is skipped,
so a failed undo can be run again. It reads the type as the load's pinned version
names it, and logs what it removed and restored as its own records and changes.
"""

import asyncio
import uuid
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.access.identity.models import Principal
from invana.backend.connectors.guard import CallRecord, Guarded
from invana.backend.connectors.pool import ConnectorPool
from invana.backend.connectors.sources.graph.base import EdgeRow, NodeUpdate
from invana.backend.connectors.sources.graph.tools import DELETE_RECORDS, UPDATE_RECORDS
from invana.backend.connectors.tools import Tool, feature, granted
from invana.backend.core.config import Settings
from invana.backend.core.db import utcnow
from invana.backend.graphdata.errors import AlreadyUndone, NotUndoable
from invana.backend.graphdata.features import UNDO_LOAD
from invana.backend.graphdata.loads import How, Load, LoadChange, LoadRecord, LoadState, RecordKind, TypeKind
from invana.backend.graphdata.run import Acting, Into, add_step, guarded_graph, into, start
from invana.backend.ontology.models.base import ModelVersion, is_provenance
from invana.backend.ontology.models.store import version_content


class UndoPreview(BaseModel):
    """What an undo would do; nothing changes."""

    removed: int  # records the load created, deleted
    edges_removed: int  # edges on them, deleted with them
    restored: int  # values put back
    kept: int  # values changed since, left as they are


@dataclass
class Remove:
    """A record the load created, still as it wrote it: deleted, its values logged."""

    record: LoadRecord
    values: list[tuple[str, Any]]  # property, value now


@dataclass
class Restore:
    """A record the load changed: the values and stamp to put back."""

    record: LoadRecord
    set: dict[str, Any]  # database key → value
    unset: list[str]  # database keys the record did not have
    values: list[tuple[str, Any, Any]]  # property, value now, value put back
    stamp_now: dict[str, Any]


@dataclass
class UndoPlan:
    """What one batch of a load's records would undo."""

    removes: list[Remove] = field(default_factory=list)
    restores: list[Restore] = field(default_factory=list)
    kept: int = 0


@dataclass
class UndoTally:
    """What an undo did, batch by batch."""

    records: int = 0
    removed: int = 0
    edges_removed: int = 0
    restored: int = 0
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


async def _pinned_type(session: AsyncSession, load: Load) -> Into:
    """The type as the load's own version names it, where it wrote."""
    version = await session.get(ModelVersion, load.version_id)
    assert version is not None
    return into(await version_content(session, version), load.type_key)


async def _records(session: AsyncSession, load_id: uuid.UUID, after: int, limit: int) -> list[LoadRecord]:
    """The records the load created or updated, in write order, after the log row ``after``."""
    found = await session.scalars(
        select(LoadRecord)
        .where(
            LoadRecord.load_id == load_id,
            LoadRecord.kind.in_([RecordKind.CREATED, RecordKind.UPDATED]),
            LoadRecord.id > after,
        )
        .order_by(LoadRecord.id)
        .limit(limit)
    )
    return list(found)


def _lookup(it: Into, key: Any) -> Any:
    return key if it.target.kind is TypeKind.NODE else tuple(key)


async def plan_undo(
    session: AsyncSession, graph: Guarded, it: Into, load_id: uuid.UUID, records: list[LoadRecord]
) -> UndoPlan:
    """Read what the graph holds now for ``records``, and decide what to remove, restore and keep."""
    plan = UndoPlan()
    logged: dict[str, list[LoadChange]] = defaultdict(list)
    for change in await session.scalars(
        select(LoadChange).where(
            LoadChange.load_id == load_id, LoadChange.record_key.in_([r.record_key for r in records])
        )
    ):
        logged[change.record_key].append(change)
    if it.target.kind is TypeKind.NODE:
        assert it.key is not None
        now = await graph.values_by_keys(it.name, it.key, [r.key for r in records])
    else:
        assert it.source is not None and it.to is not None
        now = await graph.edges_by_ends(it.name, it.source, it.to, [tuple(r.key) for r in records])

    def db(name: str) -> str:
        prop = it.target.property(name)
        return prop.db_key if prop else name  # a property since dropped is still stored under its name

    for record in records:
        stored = now.get(_lookup(it, record.key))
        if stored is None:
            continue  # gone already
        changes = logged[record.record_key]
        if record.kind is RecordKind.CREATED:
            since = sum(1 for c in changes if stored.get(db(c.property)) != c.after)
            plan.kept += since
            if not since:
                plan.removes.append(Remove(record, [(c.property, stored.get(db(c.property))) for c in changes]))
            continue
        restore, kept = _restore_of(record, changes, stored, db, load_id)
        plan.kept += kept
        if restore is not None:
            plan.restores.append(restore)
    return plan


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
    if not restore.values:
        return None, kept
    if not kept and stored.get("_inv_load_id") == str(load_id):
        before = record.stamp_before or {}
        restore.set.update(before)
        restore.unset += [k for k in restore.stamp_now if k not in before]
    return restore, kept


def _needed(removed: int, restored: int) -> list[Tool]:
    return [t for t, n in ((DELETE_RECORDS, removed), (UPDATE_RECORDS, restored)) if n]


@feature(UNDO_LOAD)
async def _previewed(acting: Acting, load: Load, it: Into, graph: Guarded) -> UndoPreview:
    counts, after = UndoTally(), 0
    while records := await _records(acting.session, load.id, after, acting.settings.load_batch):
        plan = await plan_undo(acting.session, graph, it, load.id, records)
        counts.removed += len(plan.removes)
        counts.restored += sum(len(r.values) for r in plan.restores)
        counts.kept += plan.kept
        if plan.removes and it.target.kind is TypeKind.NODE:
            assert it.key is not None
            counts.edges_removed += await graph.count_edges(it.name, it.key, [r.record.key for r in plan.removes])
        after = records[-1].id
    preview = UndoPreview(
        removed=counts.removed, edges_removed=counts.edges_removed, restored=counts.restored, kept=counts.kept
    )
    graph.require(*_needed(preview.removed, preview.restored))
    return preview


async def preview_undo(acting: Acting, load: Load) -> UndoPreview:
    """What undoing ``load`` would do, read against the graph now; the tools it needs are asked for."""
    await _undoable(acting.session, load)
    it = await _pinned_type(acting.session, load)
    return await _previewed(acting, load, it, await guarded_graph(acting, load.graph_id))


async def undo_load(acting: Acting, load: Load) -> Load:
    """Start undoing ``load``: the undo load, ``running``; ``load.busy`` while another load into the type runs."""
    await _undoable(acting.session, load)
    it = await _pinned_type(acting.session, load)
    preview = await _previewed(acting, load, it, await guarded_graph(acting, load.graph_id))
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
            it = await _pinned_type(session, load)
            graph = await guarded_graph(acting, load.graph_id)
            preview = undo.preview or {}
        await _undo(pool, undo_id, load_id, it, graph, settings.load_batch, preview, counts)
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
    it: Into,
    graph: Guarded,
    batch: int,
    preview: dict[str, Any],
    counts: UndoTally,
) -> None:
    graph.require(*_needed(preview.get("removed", 0), preview.get("restored", 0)))
    after = 0
    while True:
        async with pool.database.session() as session:
            records = await _records(session, load_id, after, batch)
            if not records:
                return
            plan = await plan_undo(session, graph, it, load_id, records)
            restoring = sum(len(r.values) for r in plan.restores)
            lacking = [t for t in _needed(len(plan.removes), restoring) if t not in granted.get()]
            if lacking:
                graph.require(*lacking)  # the graph changed since the preview; refused if the role lacks it
            undo = await session.get(Load, undo_id)
            assert undo is not None
            if plan.removes:
                counts.edges_removed += await _remove(graph, it, plan.removes)
                session.add_all(_logged_removes(undo, plan.removes))
                await session.commit()
                counts.removed += len(plan.removes)
            restored = await _restore(graph, it, plan.restores)
            session.add_all(_logged_restores(undo, restored))
            await session.commit()
            counts.restored += sum(len(r.values) for r in restored)
            counts.kept += plan.kept
            counts.records += len(records)
            await session.execute(update(Load).where(Load.id == undo_id).values(progress=counts.records))
            after = records[-1].id


async def _remove(graph: Guarded, it: Into, removes: list[Remove]) -> int:
    """Delete the records; how many edges went with them."""
    if it.target.kind is TypeKind.NODE:
        assert it.key is not None
        return (await graph.delete_nodes(it.name, it.key, [r.record.key for r in removes])).edges
    assert it.source is not None and it.to is not None
    rows = [EdgeRow(source=r.record.key[0], target=r.record.key[1]) for r in removes]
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
    edges = [EdgeRow(source=r.record.key[0], target=r.record.key[1], set=r.set, unset=r.unset) for r in restores]
    gone = {(e.source, e.target) for e in await graph.update_edges(it.name, it.source, it.to, edges)}
    return [r for r in restores if tuple(r.record.key) not in gone]


def _common(undo: Load, record: LoadRecord) -> dict[str, Any]:
    return {"load_id": undo.id, "graph_id": undo.graph_id, "type_key": undo.type_key, "record_key": record.record_key}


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
        if error is not None:
            undo.state, undo.error = LoadState.FAILED, error
            add_step(undo, "written", f"stopped: {error}")
        else:
            undo.state = LoadState.WRITTEN
            add_step(undo, "written", f"{counts.removed} removed, {counts.restored} values restored")
            load = await session.get(Load, load_id)
            if load is not None:
                load.state = LoadState.UNDONE
        add_step(undo, "counted", f"{counts.edges_removed} edges removed with them, {counts.kept} values kept")
        undo.finished_at = utcnow()
