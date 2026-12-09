"""A load's log read back: the values it changed, the rows it refused, and the file it read.

Every value reads as it was logged, as the Graph's owner sees every value and Undo needs them::

    page = await load_changes(session, load, property="runways", limit=50)
    refused = await load_refusals(session, load)
    async for line in refusals_csv(session, load): ...     # the refused rows, with a reason column
    name, chunks = await load_file(acting, load)                   # the uploaded file, through storage
"""

import csv
import io
import uuid
from collections.abc import AsyncIterator
from typing import Any

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.connectors.storage import storage
from invana.backend.core.errors import NotFound
from invana.backend.graphdata.loads import Load, LoadChange, LoadRecord, LoadRefusal, RecordKind
from invana.backend.graphdata.records import LoadRef, load_refs
from invana.backend.graphdata.run import Acting

CSV_PAGE = 1_000  # refusals read at a time for the CSV


class ChangeRow(BaseModel):
    """One value a load wrote, with the value before it and the later write that replaced it, if any."""

    id: int  # the cursor to read after
    record_key: str
    kind: RecordKind  # what the load did to the record
    property: str
    before: Any
    after: Any
    since: LoadRef | None  # a later load that wrote this value again


class RefusalRow(BaseModel):
    """One reason a row was kept out."""

    id: int
    row: int
    record_key: str | None
    property: str | None
    code: str
    message: str
    values: dict[str, Any]  # the row as read


async def load_changes(
    session: AsyncSession,
    load: Load,
    *,
    q: str | None = None,
    kind: RecordKind | None = None,
    property: str | None = None,  # the API's word
    after: int | None = None,
    limit: int = 50,
) -> list[ChangeRow]:
    """The values ``load`` wrote, in write order, after the change ``after``; ``q`` matches the record key."""
    query = (
        select(LoadChange, LoadRecord.kind)
        .join(LoadRecord, (LoadRecord.load_id == LoadChange.load_id) & (LoadRecord.record_key == LoadChange.record_key))
        .where(LoadChange.load_id == load.id)
    )
    if q:
        query = query.where(LoadChange.record_key.icontains(q, autoescape=True))
    if kind is not None:
        query = query.where(LoadRecord.kind == kind)
    if property is not None:
        query = query.where(LoadChange.property == property)
    if after is not None:
        query = query.where(LoadChange.id > after)
    rows = list(await session.execute(query.order_by(LoadChange.id).limit(limit)))
    since = await _since(session, load, [c for c, _ in rows])
    refs = await load_refs(session, set(since.values()))
    return [
        ChangeRow(
            id=c.id,
            record_key=c.record_key,
            kind=k,
            property=c.property,
            before=c.before,
            after=c.after,
            since=refs.get(since[c.id]) if c.id in since else None,
        )
        for c, k in rows
    ]


async def _since(session: AsyncSession, load: Load, changes: list[LoadChange]) -> dict[int, uuid.UUID]:
    """Change id → the load that next wrote the same property of the same record."""
    if not changes:
        return {}
    later = await session.execute(
        select(LoadChange.record_key, LoadChange.property, LoadChange.id, LoadChange.load_id)
        .where(
            LoadChange.graph_id == load.graph_id,
            LoadChange.type_key == load.type_key,
            LoadChange.record_key.in_({c.record_key for c in changes}),
            LoadChange.id > min(c.id for c in changes),
            LoadChange.load_id != load.id,
        )
        .order_by(LoadChange.id)
    )
    found: dict[int, uuid.UUID] = {}
    written = list(later)
    for c in changes:
        nxt = next(
            (w for w in written if w.record_key == c.record_key and w.property == c.property and w.id > c.id), None
        )
        if nxt is not None:
            found[c.id] = nxt.load_id
    return found


async def load_refusals(
    session: AsyncSession, load: Load, *, after: int | None = None, limit: int = 50
) -> list[RefusalRow]:
    """The reasons ``load`` kept rows out, in row order, after the refusal ``after``."""
    query = select(LoadRefusal).where(LoadRefusal.load_id == load.id)
    if after is not None:
        query = query.where(LoadRefusal.id > after)
    found = await session.scalars(query.order_by(LoadRefusal.id).limit(limit))
    return [
        RefusalRow(
            id=r.id,
            row=r.row,
            record_key=r.record_key,
            property=r.property,
            code=r.code,
            message=r.message,
            values=r.values,
        )
        for r in found
    ]


async def refusals_csv(session: AsyncSession, load: Load) -> AsyncIterator[str]:
    """The refused rows as CSV, the source's columns then ``reason`` (every reason of a row, joined)."""
    columns = [c for c in load.columns if c != "reason"]

    def line(values: list[Any]) -> str:
        out = io.StringIO()
        csv.writer(out).writerow(values)
        return out.getvalue()

    yield line([*columns, "reason"])
    current: tuple[int, dict[str, Any], list[str]] | None = None
    last = 0
    while page := list(
        await session.scalars(
            select(LoadRefusal)
            .where(LoadRefusal.load_id == load.id, LoadRefusal.id > last)
            .order_by(LoadRefusal.id)
            .limit(CSV_PAGE)
        )
    ):
        for r in page:
            if current is not None and current[0] != r.row:
                yield line([*(current[1].get(c, "") for c in columns), "; ".join(current[2])])
                current = None
            if current is None:
                current = (r.row, r.values, [])
            current[2].append(r.message)
        last = page[-1].id
    if current is not None:
        yield line([*(current[1].get(c, "") for c in columns), "; ".join(current[2])])


async def load_file(acting: Acting, load: Load) -> tuple[str, AsyncIterator[bytes]]:
    """The file an upload load read, as its name and its bytes, through storage as the person acting."""
    if load.file_path is None:
        raise NotFound("This load read a dataset, not an uploaded file.")
    files = await storage(acting.session, acting.pool, acting.principal, acting.record)
    return load.source, files.read_file(load.file_path)
