"""``FileConnector``: CSV, JSON and JSON Lines files in a store, read as datasets.

A dataset is a ``.csv``, ``.json`` or ``.jsonl`` file under the connection's
prefix, named by its path below it. The store is the subclass's: it lists the
files and reads the first bytes of one, and everything else is here::

    class S3Connector(FileConnector):
        async def _list(self, limit: int) -> list[StoredFile]: ...
        async def _read(self, file: StoredFile, limit: int) -> bytes: ...
        async def _stat(self, name: str) -> StoredFile | None: ...
        async def _get(self, name: str) -> BinaryIO: ...
        async def _put(self, name: str, source: BinaryIO, size: int, *, new: bool) -> None: ...
        async def _remove(self, name: str) -> None: ...

At most ``MAX_FILES`` files are listed, and at most ``MAX_READ`` bytes of one
are read, so a large store or file never makes a slow read. A file's fields come
from the rows in its first ``HEAD`` bytes; a ``.json`` file cannot be read in
part, so it is read whole, and one over ``MAX_READ`` is refused. ``stats()``
lists the files without reading any.
"""

import asyncio
import codecs
import csv
import io
import json
import tempfile
from abc import abstractmethod
from collections.abc import AsyncIterable, AsyncIterator, Callable, Iterator
from dataclasses import dataclass
from itertools import islice
from typing import Any, BinaryIO

from invana.backend.connectors.sources.datasets.base import BATCH, Dataset, DatasetConnector, DatasetField
from invana.backend.connectors.sources.datasets.tools import (
    CREATE_FILES,
    DELETE_FILES,
    LIST_DATASETS,
    READ_ROWS,
    UPDATE_FILES,
)
from invana.backend.connectors.stats import Figure, Stats
from invana.backend.connectors.tools import tool
from invana.backend.core.errors import Conflict, NotFound, SourceRefused, ValidationFailed

FORMATS = (".csv", ".json", ".jsonl")
MAX_FILES = 1_000
MAX_READ = 1_000_000  # bytes of one file a read takes
HEAD = 65_536  # bytes of one file its fields are read from
SAMPLE_ROWS = 100
READS_AT_ONCE = 8
CHUNK = 1_048_576  # bytes read_file yields at a time
SPOOL = 8_388_608  # bytes of a file being written kept in memory before it spills to a temporary file


@dataclass(frozen=True)
class StoredFile:
    """A file the store holds: its path below the connection's prefix, and its size."""

    name: str
    size: int  # bytes


def readable(name: str) -> bool:
    """Whether a file is one the connector reads, by its suffix."""
    return name.lower().endswith(FORMATS)


def parse(name: str, data: bytes, truncated: bool) -> list[dict[str, Any]]:
    """The rows in a file's bytes; ``truncated`` drops a last line cut short. Raises ``ValueError`` or ``csv.Error``."""
    text = data.decode("utf-8-sig", errors="replace")
    suffix = name.lower().rsplit(".", 1)[-1]
    if suffix == "json":
        if truncated:
            raise ValueError(f"it is over {MAX_READ:,} bytes; JSON cannot be read in part, so use JSON Lines or CSV")
        value = json.loads(text)
        if isinstance(value, dict):
            return [value]
        if isinstance(value, list) and all(isinstance(v, dict) for v in value):
            return value
        raise ValueError("it holds neither an object nor an array of objects")
    if truncated:
        text = text[: text.rfind("\n") + 1]
    if suffix == "csv":
        return [{k: v for k, v in row.items() if k is not None} for row in csv.DictReader(io.StringIO(text))]
    rows = []
    for number, line in enumerate(text.splitlines(), 1):
        if line.strip():
            value = json.loads(line)
            if not isinstance(value, dict):
                raise ValueError(f"line {number} is not an object")
            rows.append(value)
    return rows


def _lines(stream: BinaryIO) -> Iterator[str]:
    """A file's text, line by line with their ends, read as UTF-8 with or without a byte order mark."""
    return iter(codecs.getreader("utf-8-sig")(stream, errors="replace"))


def stream_rows(name: str, stream: BinaryIO) -> Iterator[dict[str, Any]]:
    """Every row of a whole file, as ``parse`` reads them, without holding more than a line of it (JSON aside)."""
    suffix = name.lower().rsplit(".", 1)[-1]
    if suffix == "json":
        yield from parse(name, stream.read(), truncated=False)
        return
    if suffix == "csv":
        for row in csv.DictReader(_lines(stream)):
            yield {k: v for k, v in row.items() if k is not None}
        return
    for number, line in enumerate(_lines(stream), 1):
        if line.strip():
            value = json.loads(line)
            if not isinstance(value, dict):
                raise ValueError(f"line {number} is not an object")
            yield value


def checked_path(path: str) -> str:
    """A file's path below the prefix, refused when it is empty, absolute or climbs out with ``..``."""
    name = path.strip()
    if not name or name.startswith("/") or "\\" in name or ".." in name.split("/"):
        raise ValidationFailed(f"{path!r} is not a path below the prefix.")
    return name


def json_type(value: Any) -> str:
    """A value's JSON type: ``string``, ``number``, ``boolean``, ``object``, ``array`` or ``null``."""
    match value:
        case None:
            return "null"
        case bool():
            return "boolean"
        case int() | float():
            return "number"
        case dict():
            return "object"
        case list():
            return "array"
    return "string"


def fields_of(rows: list[dict[str, Any]]) -> list[DatasetField]:
    """Every key in the first ``SAMPLE_ROWS`` rows, typed by its first value that is not null."""
    types: dict[str, str] = {}
    for row in rows[:SAMPLE_ROWS]:
        for key, value in row.items():
            if types.get(key, "null") == "null":
                types[key] = json_type(value)
    return [DatasetField(name=name, type=kind) for name, kind in types.items()]


class FileConnector(DatasetConnector):
    """Files in a store: the readable ones under the prefix, and the first rows of one."""

    @abstractmethod
    async def _list(self, limit: int) -> list[StoredFile]:
        """Up to ``limit`` files of any kind under the prefix, in the store's order."""

    @abstractmethod
    async def _read(self, file: StoredFile, limit: int) -> bytes:
        """The first ``limit`` bytes of ``file``."""

    @abstractmethod
    async def _stat(self, name: str) -> StoredFile | None:
        """The file at ``name`` below the prefix, or ``None`` when the store holds none."""

    @abstractmethod
    async def _get(self, name: str) -> BinaryIO:
        """The file at ``name``, open to read whole; its ``read`` blocks, so it is called through ``_call``."""

    @abstractmethod
    async def _put(self, name: str, source: BinaryIO, size: int, *, new: bool) -> None:
        """Write ``size`` bytes from ``source`` to ``name``; when ``new``, ``Conflict`` if the store holds it."""

    @abstractmethod
    async def _remove(self, name: str) -> None:
        """Remove the file at ``name``."""

    async def _call[T](self, call: Callable[[], T]) -> T:
        """Run a blocking call on the store, or on a stream it opened, in a worker thread."""
        return await asyncio.to_thread(call)

    async def _held(self, path: str) -> StoredFile:
        """The file at ``path``, or ``NotFound``."""
        file = await self._stat(checked_path(path))
        if file is None:
            raise NotFound(f"{self.manifest.title} holds no file {path!r}.")
        return file

    async def iter_rows(self, dataset: str, batch: int = BATCH) -> AsyncIterator[list[dict[str, Any]]]:
        file = await self._held(dataset)
        if not readable(file.name):
            raise NotFound(f"{self.manifest.title} holds no file {dataset!r} it reads as rows.")
        stream = await self._get(file.name)
        rows = stream_rows(file.name, stream)
        try:
            while found := await self._call(lambda: list(islice(rows, batch))):
                yield found
        except (ValueError, csv.Error) as error:
            raise SourceRefused(f"{self.manifest.title} cannot read {dataset!r} as rows: {error}") from error
        finally:
            stream.close()

    @tool(READ_ROWS)
    async def read_file(self, path: str) -> AsyncIterator[bytes]:
        """A file's bytes, whole, ``CHUNK`` at a time; ``NotFound`` when the store holds none at ``path``."""
        file = await self._held(path)
        stream = await self._get(file.name)
        try:
            while chunk := await self._call(lambda: stream.read(CHUNK)):
                yield chunk
        finally:
            stream.close()

    async def _write(self, name: str, chunks: AsyncIterable[bytes], *, new: bool) -> StoredFile:
        with tempfile.SpooledTemporaryFile(max_size=SPOOL) as spool:
            size = 0
            async for chunk in chunks:
                await self._call(lambda chunk=chunk: spool.write(chunk))
                size += len(chunk)
            spool.seek(0)
            await self._put(name, spool, size, new=new)
        return StoredFile(name=name, size=size)

    @tool(CREATE_FILES)
    async def create_file(self, path: str, chunks: AsyncIterable[bytes]) -> StoredFile:
        """Write a new file at ``path``; ``Conflict`` when the store already holds one there."""
        name = checked_path(path)
        if await self._stat(name) is not None:
            raise Conflict(f"{self.manifest.title} already holds {path!r}.")
        return await self._write(name, chunks, new=True)

    @tool(UPDATE_FILES)
    async def replace_file(self, path: str, chunks: AsyncIterable[bytes]) -> StoredFile:
        """Overwrite the file at ``path``; ``NotFound`` when the store holds none there."""
        file = await self._held(path)
        return await self._write(file.name, chunks, new=False)

    @tool(DELETE_FILES)
    async def delete_file(self, path: str) -> None:
        """Remove the file at ``path``; ``NotFound`` when the store holds none there."""
        file = await self._held(path)
        await self._remove(file.name)

    @tool(LIST_DATASETS)
    async def file_names(self) -> tuple[list[str], bool]:
        """The paths of the first ``MAX_FILES`` files of any kind, and whether the store holds more; never read."""
        files, more = await self._listing()
        return [f.name for f in files], more

    async def _listing(self) -> tuple[list[StoredFile], bool]:
        """The first ``MAX_FILES`` files, and whether the store holds more."""
        files = await self._list(MAX_FILES + 1)
        return files[:MAX_FILES], len(files) > MAX_FILES

    async def _fields(self, file: StoredFile) -> list[DatasetField]:
        """A file's fields from its first rows; none when it cannot be read as rows."""
        limit = MAX_READ if file.name.lower().endswith(".json") else HEAD
        if file.name.lower().endswith(".json") and file.size > MAX_READ:
            return []
        data = await self._read(file, limit)
        try:
            return fields_of(parse(file.name, data, truncated=file.size > limit))
        except ValueError, csv.Error:
            return []

    async def datasets(self) -> list[Dataset]:
        files = [f for f in (await self._listing())[0] if readable(f.name)]
        reads = asyncio.Semaphore(READS_AT_ONCE)

        async def one(file: StoredFile) -> Dataset:
            async with reads:
                fields = await self._fields(file)
            return Dataset(name=file.name, kind="file", count=None, fields=fields)

        return list(await asyncio.gather(*(one(f) for f in files)))

    async def rows(self, dataset: str, limit: int) -> list[dict[str, Any]]:
        files, _ = await self._listing()
        file = next((f for f in files if f.name == dataset and readable(f.name)), None)
        if file is None:
            raise NotFound(f"{self.manifest.title} holds no file {dataset!r}.")
        data = b"" if file.name.lower().endswith(".json") and file.size > MAX_READ else await self._read(file, MAX_READ)
        try:
            return parse(file.name, data, truncated=file.size > MAX_READ)[:limit]
        except (ValueError, csv.Error) as error:
            raise SourceRefused(f"{self.manifest.title} cannot read {dataset!r} as rows: {error}") from error

    async def stats(self) -> Stats:
        """How many files read as datasets, and their size added up; listed, never read."""
        listed, more = await self._listing()
        files = [f for f in listed if readable(f.name)]
        return Stats(
            figures=[
                Figure(
                    key="datasets",
                    label="Datasets",
                    value=len(files),
                    caption=f"first {MAX_FILES:,} files" if more else None,
                ),
                Figure(key="size_bytes", label="Size", value=sum(f.size for f in files)),
            ]
        )
