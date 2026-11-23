"""``GraphConnector`` and the shapes a graph read returns.

A graph is read only through these fixed reads; a connector never takes
free-text Cypher or Gremlin. ``limit`` is 1 to ``MAX_LIMIT``. Property keys are
read from a sample of up to ``PROPERTY_SAMPLE`` elements per label.

A connector whose manifest lists the ``indexes`` capability also lists, creates
and drops indexes and uniqueness constraints on node labels, which a model's
publish uses::

    current = await graph.indexes()
    result = await graph.apply_index_changes([IndexChange(action="create", index=wanted)])
    if result.failed: ...

Every graph connector also counts what a model's rules would meet in the data,
exactly and inside the database, so a publish can check a uniqueness constraint
before it creates one and warn about rules the database does not enforce::

    repeats = await graph.duplicates("Engine", ("serial",))           # Duplicates(values=14, nodes=31)
    missing = await graph.violations("Engine", "serial", ValueRule(kind="missing"))
"""

import re
from abc import abstractmethod
from collections.abc import Awaitable, Callable
from datetime import date, datetime, time, timedelta
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from invana.backend.connectors.base import Connector
from invana.backend.core.errors import InvanaError, ValidationFailed

MAX_LIMIT = 200
PROPERTY_SAMPLE = 100


class Node(BaseModel):
    """A vertex: its id as a string, its labels and its properties."""

    id: str
    labels: list[str]
    properties: dict[str, Any]


class Edge(BaseModel):
    """A relationship between two nodes, by their ids."""

    id: str
    type: str
    source: str
    target: str
    properties: dict[str, Any]


class Subgraph(BaseModel):
    """Some nodes and the edges among them."""

    nodes: list[Node]
    edges: list[Edge]


class LabelInfo(BaseModel):
    """A node label or relationship type, how many there are, and the property keys seen."""

    name: str
    count: int
    properties: list[str]


class GraphSchema(BaseModel):
    """What a graph holds, by label."""

    node_labels: list[LabelInfo]
    relationship_types: list[LabelInfo]


class IndexKind(StrEnum):
    """What an index on a node label's property is for."""

    RANGE = "range"
    TEXT = "text"
    POINT = "point"
    UNIQUE = "unique"  # a uniqueness constraint


class IndexInfo(BaseModel):
    """An index or uniqueness constraint on one node label's properties."""

    model_config = ConfigDict(frozen=True)

    label: str
    keys: tuple[str, ...]
    kind: IndexKind
    name: str | None = None  # the database's own name; null for one not created yet

    @property
    def target(self) -> tuple[str, tuple[str, ...], IndexKind]:
        """What it indexes, regardless of its name: two infos with one target are the same index."""
        return (self.label, self.keys, self.kind)

    def default_name(self) -> str:
        """``invana_<label>_<keys>_<kind>`` in lowercase letters, digits and ``_``."""
        raw = "_".join(["invana", self.label, *self.keys, self.kind.value]).lower()
        return re.sub(r"[^a-z0-9_]", "_", raw)


class IndexChange(BaseModel):
    """One index or constraint to create or drop."""

    action: Literal["create", "drop"]
    index: IndexInfo


class Duplicates(BaseModel):
    """Value combinations that more than one node of a label holds."""

    values: int  # combinations held by more than one node
    nodes: int  # the nodes holding them


class ValueRule(BaseModel):
    """A rule on one property's values that the database does not enforce."""

    kind: Literal["missing", "below", "above", "outside"]
    bound: float | str | None = None  # for below and above; compared as the value is stored
    values: list[str] = []  # for outside: the allowed values


class AppliedChanges(BaseModel):
    """What ``apply_index_changes`` did: the changes applied, and the one that failed with its reason."""

    applied: list[IndexChange]
    failed: IndexChange | None = None
    error: str | None = None


def plain(value: Any) -> Any:
    """Turn a driver value into JSON: lists and dicts recurse, times become ISO text, the rest becomes a string."""
    if value is None or isinstance(value, bool | int | float | str):
        return value
    if isinstance(value, list | tuple | set):
        return [plain(v) for v in value]
    if isinstance(value, dict):
        return {str(k): plain(v) for k, v in value.items()}
    if isinstance(value, datetime | date | time):
        return value.isoformat()
    if isinstance(value, timedelta):
        return value.total_seconds()
    iso = getattr(value, "iso_format", None)  # the neo4j driver's own temporal types
    return iso() if callable(iso) else str(value)


class GraphConnector(Connector):
    """A graph database: its schema, samples of a label, and a node's neighbours."""

    @abstractmethod
    async def schema(self) -> GraphSchema:
        """Every node label and relationship type, with counts and property keys."""

    @abstractmethod
    async def sample(self, label: str, limit: int) -> list[Node]:
        """Up to ``limit`` nodes with ``label``."""

    @abstractmethod
    async def neighbours(self, node_id: str, limit: int) -> Subgraph:
        """The node, up to ``limit`` of its neighbours, and the edges joining them."""

    @abstractmethod
    async def duplicates(self, label: str, keys: tuple[str, ...]) -> Duplicates:
        """How many value combinations of ``keys`` repeat among the ``label`` nodes holding every key."""

    @abstractmethod
    async def violations(self, label: str, key: str, rule: ValueRule) -> int:
        """How many ``label`` nodes break ``rule`` on ``key``; a node without the key breaks only ``missing``."""

    async def refuse_repeats(self, index: IndexInfo) -> None:
        """Refuse a uniqueness constraint whose keys already repeat; for a database that would build it anyway."""
        found = await self.duplicates(index.label, index.keys)
        if found.values:
            raise ValidationFailed(
                f"{index.label}.{', '.join(index.keys)}: {found.values} repeating values across {found.nodes} nodes."
            )

    async def indexes(self) -> list[IndexInfo]:
        """Every index and uniqueness constraint on node labels. A connector that cannot manage them refuses."""
        raise ValidationFailed(f"{self.manifest.title} does not manage indexes through Invana.")

    async def apply_index_changes(self, changes: list[IndexChange]) -> AppliedChanges:
        """Apply ``changes`` in order, stopping at the first that fails. A connector that cannot manage them refuses."""
        raise ValidationFailed(f"{self.manifest.title} does not manage indexes through Invana.")

    async def apply_each(
        self, changes: list[IndexChange], apply: Callable[[IndexChange], Awaitable[None]]
    ) -> AppliedChanges:
        """Run ``apply`` per change until one raises; what ran and what failed come back, never an exception."""
        done: list[IndexChange] = []
        for change in changes:
            try:
                await apply(change)
            except InvanaError as error:
                return AppliedChanges(applied=done, failed=change, error=error.detail)
            done.append(change)
        return AppliedChanges(applied=done)
