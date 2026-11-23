"""``FileConnector``: CSV, JSON and JSON Lines files in a store, read as datasets.

A dataset is a ``.csv``, ``.json`` or ``.jsonl`` file under the connection's
prefix, named by its path below it. The store is the subclass's: it lists the
files and reads the first bytes of one, and everything else is here::

    class S3Connector(FileConnector):
        async def _list(self, limit: int) -> list[StoredFile]: ...
        async def _read(self, file: StoredFile, limit: int) -> bytes: ...

At most ``MAX_FILES`` files are listed, and at most ``MAX_READ`` bytes of one
are read, so a large store or file never makes a slow read. A file's fields come
from the rows in its first ``HEAD`` bytes; a ``.json`` file cannot be read in
part, so it is read whole, and one over ``MAX_READ`` is refused. ``stats()``
lists the files without reading any.
"""

import asyncio
import csv
import io
import json
from abc import abstractmethod
from dataclasses import dataclass
from typing import Any

from invana.backend.connectors.sources.datasets.base import Dataset, DatasetConnector, DatasetField
from invana.backend.connectors.stats import Figure, Stats
from invana.backend.core.errors import NotFound, SourceRefused

FORMATS = (".csv", ".json", ".jsonl")
MAX_FILES = 1_000
MAX_READ = 1_000_000  # bytes of one file a read takes
HEAD = 65_536  # bytes of one file its fields are read from
SAMPLE_ROWS = 100
READS_AT_ONCE = 8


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
        """Up to ``limit`` readable files under the prefix, in the store's order."""

    @abstractmethod
    async def _read(self, file: StoredFile, limit: int) -> bytes:
        """The first ``limit`` bytes of ``file``."""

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
        files, _ = await self._listing()
        reads = asyncio.Semaphore(READS_AT_ONCE)

        async def one(file: StoredFile) -> Dataset:
            async with reads:
                fields = await self._fields(file)
            return Dataset(name=file.name, kind="file", count=None, fields=fields)

        return list(await asyncio.gather(*(one(f) for f in files)))

    async def rows(self, dataset: str, limit: int) -> list[dict[str, Any]]:
        files, _ = await self._listing()
        file = next((f for f in files if f.name == dataset), None)
        if file is None:
            raise NotFound(f"{self.manifest.title} holds no file {dataset!r}.")
        data = b"" if file.name.lower().endswith(".json") and file.size > MAX_READ else await self._read(file, MAX_READ)
        try:
            return parse(file.name, data, truncated=file.size > MAX_READ)[:limit]
        except (ValueError, csv.Error) as error:
            raise SourceRefused(f"{self.manifest.title} cannot read {dataset!r} as rows: {error}") from error

    async def stats(self) -> Stats:
        """How many files, and their size added up; listed, never read."""
        files, more = await self._listing()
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
