"""``GraphConnector`` and the shapes a graph read returns.

Block 3 reads graphs only through these fixed reads; free-text Cypher or Gremlin
waits for the QueryPlan gate. ``limit`` is 1 to ``MAX_LIMIT``. Property keys are
read from a sample of up to ``PROPERTY_SAMPLE`` elements per label.
"""

from abc import abstractmethod
from datetime import date, datetime, time, timedelta
from typing import Any

from pydantic import BaseModel

from invana.backend.connectors.base import Connector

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
