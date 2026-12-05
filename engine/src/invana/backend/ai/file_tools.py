"""File steps: a run lists, reads and writes files on the person's file stores, through the gateway.

A file is not a record: its text goes to the LLM, at the access the job and the LLM's cap give its path, Read or
None. The three tools are offered when the job gives a path on a store of the person's; ``store`` names one::

    offers = await offered(pool, principal, record, reach)          # list_files · read_file · write_file
    args = {"store": "cases", "path": "a.md"}
    text = await call(gate, pool, principal, record, reach, llm, offers["read_file"], args)

Each call is checked in order (the store's switch in Settings, the path in the job, for a read the path in the LLM's
cap), written as a ``file_read`` or ``file_write`` step, run and settled. A write keeps what the path held in
``file_undo``, so the person can put it back from Activity (``undo``) for ``UNDO_DAYS``.
"""

import base64
import hashlib
import json
import time
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, Literal

from sqlalchemy import delete, update
from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.access.identity.models import Principal
from invana.backend.connectors.connections import Connection, get_connection
from invana.backend.connectors.guard import CallRecord, Guarded
from invana.backend.connectors.pool import ConnectorPool
from invana.backend.connectors.sources.datasets.files import FileConnector, checked_path
from invana.backend.connectors.sources.datasets.tools import CREATE_FILES, LIST_DATASETS, READ_ROWS, UPDATE_FILES
from invana.backend.connectors.sources.llm.base import ToolSpec
from invana.backend.connectors.tools import Tool
from invana.backend.core.db import Database, utcnow
from invana.backend.core.errors import InvanaError, NotFound, ValidationFailed
from invana.backend.core.logging import get_logger
from invana.backend.core.secrets import SecretBox
from invana.backend.policies.compiled import FileAccess, Reach
from invana.backend.policies.errors import FileChangedSince, FileNotText, FileTooLarge, PathRefused, ToolOff
from invana.backend.policies.gateway import Gateway
from invana.backend.policies.models import FileUndo, RunStep, StepKind, StepState

log = get_logger(__name__)

READ_CHARS = 20_000  # characters of a file one read answers
MAX_BYTES = 1_000_000  # bytes of a file a read or a write takes
UNDO_DAYS = 30
HELD_BACK_NAMED = 10  # paths a listing's refusal names before "and N more"

Verb = Literal["list", "read", "write"]
PATH = {
    "type": "string",
    "description": "The file's whole path, exactly as list_files answers it; keep every folder in it, even one "
    "named like the store.",
}


@dataclass(frozen=True)
class FileOffer:
    """One file tool as the LLM is offered it, and the stores it reaches, by name."""

    spec: ToolSpec
    verb: Verb
    stores: dict[str, Connection]
    writes: bool


def _spec(name: str, description: str, stores: list[str], properties: dict[str, Any], required: list[str]) -> ToolSpec:
    return ToolSpec(
        name=name,
        description=description,
        input_schema={
            "type": "object",
            "properties": {"store": {"type": "string", "enum": stores}} | properties,
            "required": ["store", *required],
        },
    )


async def offered(
    pool: ConnectorPool, principal: Principal, record: CallRecord | None, reach: Reach
) -> dict[str, FileOffer]:
    """``list_files`` and ``read_file`` over the stores the job gives a path to read on, and ``write_file`` over the
    ones it gives Read and write on; none when the job gives no path on a file store of the person's."""
    if reach.job is None:
        return {}
    readable: dict[str, Connection] = {}
    writable: dict[str, Connection] = {}
    async with pool.database.session() as session:
        stores = [(await session.get(Connection, c), paths) for c, paths in reach.job.paths.items()]
    for store, paths in stores:
        if store is None or store.owner_id != principal.user_id:
            continue
        try:
            if not isinstance((await pool.guarded(store, principal, record)).connector, FileConnector):
                continue
        except InvanaError, OSError:
            log.warning("file_store_not_opened", store=str(store.id))
            continue
        if any(access is not FileAccess.NONE for _, access in paths):
            readable[store.name] = store
        if any(access is FileAccess.READ_WRITE for _, access in paths):
            writable[store.name] = store
    found: dict[str, FileOffer] = {}
    if readable:
        names = sorted(readable)
        found["list_files"] = FileOffer(
            _spec(
                "list_files",
                "The files of a store you may read, by path, under an optional prefix; `more`: the store holds more "
                "than were listed; `held_back`: files under the prefix your access does not reach.",
                names,
                {"prefix": {"type": "string"}},
                [],
            ),
            "list",
            readable,
            writes=False,
        )
        found["read_file"] = FileOffer(
            _spec(
                "read_file",
                f"A text file's text, {READ_CHARS:,} characters at a time from `offset`; read on from `next_offset`.",
                names,
                {"path": PATH, "offset": {"type": "integer", "minimum": 0}},
                ["path"],
            ),
            "read",
            readable,
            writes=False,
        )
    if writable:
        found["write_file"] = FileOffer(
            _spec(
                "write_file",
                "Write text to a file: `replace: false` makes a new one, `replace: true` replaces one the store holds. "
                "The person can undo it.",
                sorted(writable),
                {"path": PATH, "text": {"type": "string"}, "replace": {"type": "boolean"}},
                ["path", "text", "replace"],
            ),
            "write",
            writable,
            writes=True,
        )
    return found


async def _bytes(chunks: AsyncIterator[bytes], path: str) -> bytes:
    """A file's bytes, whole; ``FileTooLarge`` past ``MAX_BYTES``."""
    out = bytearray()
    async for chunk in chunks:
        out += chunk
        if len(out) > MAX_BYTES:
            raise FileTooLarge(f"{path} is over {MAX_BYTES:,} bytes.")
    return bytes(out)


async def _one(data: bytes) -> AsyncIterator[bytes]:
    yield data


def _text(data: bytes, path: str) -> str:
    """A file's bytes as text; ``FileNotText`` when they are not UTF-8 text."""
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise FileNotText(f"{path} is not a text file; only UTF-8 text is read.") from None
    if "\x00" in text:
        raise FileNotText(f"{path} is not a text file; only UTF-8 text is read.")
    return text


def _switch(store: Guarded, tool: Tool) -> None:
    if not store.access.allows(tool):
        raise ToolOff(f"{tool.title} is off on {store.access.connection_name} in Settings.", side="settings")


async def call(
    gate: Gateway,
    pool: ConnectorPool,
    principal: Principal,
    record: CallRecord | None,
    reach: Reach,
    llm: Connection,
    offer: FileOffer,
    arguments: dict[str, Any],
) -> str:
    """Check, write, run and settle one file call; the answer for the LLM. A refusal or a failure raises, its message
    the LLM's answer."""
    name = str(arguments.get("store") or "")
    store = offer.stores.get(name)
    if store is None:
        raise NotFound(f"There is no store {name!r} to {offer.verb} on; the stores are {', '.join(offer.stores)}.")
    guarded = await pool.guarded(store, principal, record)
    if offer.verb == "list":
        return await _list(gate, guarded, reach, llm, store, str(arguments.get("prefix") or ""))
    path = checked_path(str(arguments.get("path") or ""))
    if offer.verb == "read":
        return await _read(gate, guarded, reach, llm, store, path, int(arguments.get("offset") or 0))
    if "text" not in arguments or "replace" not in arguments:
        raise ValidationFailed("write_file needs text and replace.")
    return await _write(gate, guarded, reach, store, path, str(arguments["text"]), bool(arguments["replace"]))


async def _checked(
    gate: Gateway,
    guarded: Guarded,
    reach: Reach,
    llm: Connection | None,
    store: Connection,
    kind: StepKind,
    path: str,
    tool: Tool,
) -> uuid.UUID:
    """Refuse a call the store's switch or the path's access leaves off, else open its step."""
    via = llm if kind is StepKind.FILE_READ else None
    try:
        _switch(guarded, tool)
    except ToolOff as error:
        await gate.refuse(kind, store, path, error, via=via)
    write = kind is StepKind.FILE_WRITE
    found = reach.path(store.id, path, write=write)
    if found.limited_by is not None or found.access is FileAccess.NONE:
        side = found.limited_by or "job"
        policy = reach.cap if side == "cap" else reach.job
        needs = "Read and write" if write else "Read"
        where = f"{llm.name}'s cap" if side == "cap" and llm else "its job"
        error = PathRefused(
            f"{path} on the store {store.name} is not {needs} in {where}.",
            side=side,
            policy=policy.name if policy else None,
            target=path,
        )
        await gate.refuse(kind, store, path, error, via=via)
    return await gate.open(kind, store, path, via=via)


async def _list(gate: Gateway, guarded: Guarded, reach: Reach, llm: Connection, store: Connection, prefix: str) -> str:
    try:
        _switch(guarded, LIST_DATASETS)
    except ToolOff as error:
        await gate.refuse(StepKind.FILE_READ, store, prefix, error, via=llm)
    step = await gate.open(StepKind.FILE_READ, store, prefix, via=llm)
    began = time.perf_counter()
    try:
        names, more = await guarded.file_names()
    except BaseException:
        await gate.settle(step, StepState.FAILED, took_ms=(time.perf_counter() - began) * 1000)
        raise
    under = {n: reach.path(store.id, n) for n in names if n.startswith(prefix)}
    files = [n for n, found in under.items() if found.access is FileAccess.READ]
    held_back = [n for n, found in under.items() if found.limited_by == "cap"]
    await gate.settle(step, StepState.SENT, took_ms=(time.perf_counter() - began) * 1000, rows=len(files))
    if held_back:
        await _refuse_held_back(gate, reach, llm, store, prefix, held_back)
    return json.dumps({"files": files, "more": more, "held_back": len(held_back)}, ensure_ascii=False)


async def _refuse_held_back(
    gate: Gateway, reach: Reach, llm: Connection, store: Connection, prefix: str, held_back: list[str]
) -> None:
    """One refused step for the paths a listing left out because the LLM's cap does not reach them; the paths the
    job leaves out were never the agent's to see, so they are not refusals."""
    shown = ", ".join(held_back[:HELD_BACK_NAMED]) + (
        f" and {len(held_back) - HELD_BACK_NAMED} more" if len(held_back) > HELD_BACK_NAMED else ""
    )
    error = PathRefused(
        f"{len(held_back)} file(s) under {prefix or 'the store'} on {store.name} are not Read in {llm.name}'s cap, "
        f"so the listing left them out: {shown}.",
        side="cap",
        policy=reach.cap.name if reach.cap else None,
        target=prefix or None,
    )
    await gate.record_refusal(StepKind.FILE_READ, store, prefix, error, via=llm)


async def _read(
    gate: Gateway, guarded: Guarded, reach: Reach, llm: Connection, store: Connection, path: str, offset: int
) -> str:
    step = await _checked(gate, guarded, reach, llm, store, StepKind.FILE_READ, path, READ_ROWS)
    began = time.perf_counter()
    try:
        data = await _bytes(guarded.read_file(path), path)
        text = _text(data, path)
    except BaseException:
        await gate.settle(step, StepState.FAILED, took_ms=(time.perf_counter() - began) * 1000)
        raise
    await gate.settle(step, StepState.SENT, took_ms=(time.perf_counter() - began) * 1000)
    end = offset + READ_CHARS
    return json.dumps(
        {
            "path": path,
            "text": text[offset:end],
            "size": len(data),
            "truncated": end < len(text),
            "next_offset": end if end < len(text) else None,
        },
        ensure_ascii=False,
    )


async def _write(
    gate: Gateway, guarded: Guarded, reach: Reach, store: Connection, path: str, text: str, replace: bool
) -> str:
    data = text.encode()
    if len(data) > MAX_BYTES:
        raise FileTooLarge(f"What you write is over {MAX_BYTES:,} bytes.")
    tool = UPDATE_FILES if replace else CREATE_FILES
    step = await _checked(gate, guarded, reach, None, store, StepKind.FILE_WRITE, path, tool)
    began = time.perf_counter()
    try:
        before = await _bytes(guarded.read_file(path), path) if replace else None
        if replace:
            written = await guarded.replace_file(path, _one(data))
        else:
            written = await guarded.create_file(path, _one(data))
        async with gate.database.session() as session:
            session.add(
                FileUndo(
                    step_id=step,
                    before=None if before is None else gate.box.encrypt({"bytes": base64.b64encode(before).decode()}),
                    after_digest=hashlib.sha256(data).hexdigest(),
                )
            )
    except BaseException:
        await gate.settle(step, StepState.FAILED, took_ms=(time.perf_counter() - began) * 1000)
        raise
    await gate.settle(step, StepState.SENT, took_ms=(time.perf_counter() - began) * 1000)
    return json.dumps({"path": path, "size": written.size, "created": not replace}, ensure_ascii=False)


UndoState = Literal["can", "done", "expired"]


async def undo_state(session: AsyncSession, step: RunStep) -> UndoState | None:
    """Whether an agent's sent write can be undone; None for any other step."""
    if step.kind is not StepKind.FILE_WRITE or step.state is not StepState.SENT or step.agent_id is None:
        return None
    row = await session.get(FileUndo, step.id)
    if row is None:
        return "expired"
    return "done" if row.undone_at is not None else "can"


async def undo(
    database: Database,
    box: SecretBox,
    key: str,
    pool: ConnectorPool,
    principal: Principal,
    record: CallRecord | None,
    step_id: uuid.UUID,
) -> uuid.UUID:
    """Put back what an agent's write replaced, or remove the file it made: a write of the person's own, as a step
    with no agent; the undo's step. ``FileChangedSince`` when the path no longer holds what the agent wrote."""
    async with database.session() as session:
        step = await session.get(RunStep, step_id)
        row = await session.get(FileUndo, step_id)
        if step is None or step.user_id != principal.user_id or row is None or row.undone_at is not None:
            raise NotFound("No such write to undo.")
        if step.connection_id is None:
            raise NotFound("The store this write went to is gone.")
        store = await get_connection(session, step.connection_id, principal.user_id)
    path = step.name
    guarded = await pool.guarded(store, principal, record)
    try:
        now = await _bytes(guarded.read_file(path), path)
    except NotFound:
        now = None
    if now is None or hashlib.sha256(now).hexdigest() != row.after_digest:
        raise FileChangedSince(
            f"{path} on the store {store.name} has changed since the agent wrote it, so it is not undone."
        )
    gate = Gateway(database, box, key, user_id=principal.user_id, agent_id=None, graph=None)
    undone = await gate.open(StepKind.FILE_UNDO, store, path)
    began = time.perf_counter()
    try:
        if row.before is None:
            await guarded.delete_file(path)
        else:
            await guarded.replace_file(path, _one(base64.b64decode(box.decrypt(row.before)["bytes"])))
    except BaseException:
        await gate.settle(undone, StepState.FAILED, took_ms=(time.perf_counter() - began) * 1000)
        raise
    async with database.session() as session:
        await session.execute(update(FileUndo).where(FileUndo.step_id == step_id).values(undone_at=utcnow()))
    await gate.settle(undone, StepState.SENT, took_ms=(time.perf_counter() - began) * 1000)
    return undone


async def drop_old_undo(session: AsyncSession) -> int:
    """Drop what writes older than ``UNDO_DAYS`` replaced; the number dropped."""
    result = await session.execute(delete(FileUndo).where(FileUndo.created_at < utcnow() - timedelta(days=UNDO_DAYS)))
    return result.rowcount or 0  # type: ignore[attr-defined]
