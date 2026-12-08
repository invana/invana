"""``DatasetConnector`` and the shapes a dataset read returns.

A dataset is anything a source holds as rows: a table or view, a hypertable or
a file. It is read only through two fixed reads,
never free text::

    for dataset in await connector.datasets():   # name, kind, count, fields; fit and earlier when a source has them
        ...
    rows = await connector.rows("public.flights", limit=25)
    async for batch in connector.iter_rows("public.flights", batch=1000):   # every row, a batch at a time
        ...

``limit`` is 1 to ``MAX_LIMIT``. Rows are plain JSON values; an unknown dataset
is ``NotFound``. ``stats()`` counts the datasets and their estimated rows; a
protocol base adds the source's size when it says.
"""

from abc import abstractmethod
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel

from invana.backend.connectors.base import Connector
from invana.backend.connectors.sources.datasets.tools import LIST_DATASETS, READ_ROWS
from invana.backend.connectors.stats import Figure, Stats
from invana.backend.connectors.tools import tool

MAX_LIMIT = 200
BATCH = 1000  # rows iter_rows yields at a time, unless asked for another size

DatasetKind = Literal["table", "view", "hypertable", "file"]


class DatasetField(BaseModel):
    """A column or field, with the source's own name for its type."""

    name: str
    type: str  # integer, timestamptz, string, …


class DatasetFit(BaseModel):
    """The type of a model a source shaped a dataset's rows for."""

    model: str
    type: str
    kind: Literal["node", "edge"]


class EarlierDataset(BaseModel):
    """An earlier version of a dataset a source keeps, read by its own name."""

    name: str
    at: datetime
    count: int | None


class Dataset(BaseModel):
    """Something a source holds as rows, by the name its reads take."""

    name: str
    kind: DatasetKind
    count: int | None  # rows; null when unknown or costly
    fields: list[DatasetField]
    fit: DatasetFit | None = None  # the type its rows were shaped for; null for most sources
    earlier: list[EarlierDataset] = []  # earlier versions, newest first; empty for most sources


class DatasetConnector(Connector):
    """A source read as datasets: what it holds, and the first rows of one."""

    @tool(LIST_DATASETS)
    @abstractmethod
    async def datasets(self) -> list[Dataset]:
        """Every dataset the source holds, by name."""

    @tool(READ_ROWS)
    @abstractmethod
    async def rows(self, dataset: str, limit: int) -> list[dict[str, Any]]:
        """Up to ``limit`` rows of ``dataset``; ``NotFound`` when the source holds no such dataset."""

    @tool(READ_ROWS)
    @abstractmethod
    def iter_rows(self, dataset: str, batch: int = BATCH) -> AsyncIterator[list[dict[str, Any]]]:
        """Every row of ``dataset``, ``batch`` at a time, as ``rows`` gives them; ``NotFound`` as ``rows``."""

    @tool(LIST_DATASETS)
    async def pinned(self, dataset: str) -> str:
        """The exact name a read of ``dataset`` reads now: a source whose datasets have versions names the version
        (``competitors/company`` → ``competitors@<fetch>/company``); any other answers ``dataset`` itself. A load
        records it and reads it, so it reads what was previewed."""
        return dataset

    async def size_bytes(self) -> int | None:
        """How much the source stores, when it says; ``None`` otherwise."""
        return None

    async def stats(self) -> Stats:
        """How many datasets, their estimated rows (when every count is known), and the source's size."""
        held = await self.datasets()
        counts = [d.count for d in held]
        figures = [Figure(key="datasets", label="Datasets", value=len(held))]
        if all(c is not None for c in counts):
            figures.append(
                Figure(key="rows", label="Rows", value=sum(c for c in counts if c is not None), caption="estimated")
            )
        size = await self.size_bytes()
        if size is not None:
            figures.append(Figure(key="size_bytes", label="Size", value=size))
        return Stats(figures=figures)
