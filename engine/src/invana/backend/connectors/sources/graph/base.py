"""``GraphConnector`` and the shapes a graph read returns.

A graph is read only through these fixed reads; a connector never takes
free-text Cypher or Gremlin. ``limit`` is 1 to ``MAX_LIMIT``. Property keys are
read from a sample of up to ``PROPERTY_SAMPLE`` elements per label.

A connector whose manifest lists the ``indexes`` capability also lists the indexes
and uniqueness constraints on node labels, which a model's publish plans against::

    current = await graph.indexes()

It never creates or drops one: Invana does not write a customer's schema, and the
enterprise edition's schema service does ([schema.py](../../../ontology/models/schema.py)).

Every graph connector also counts what a model's rules would meet in the data,
exactly and inside the database, so a publish can check a uniqueness constraint
before it creates one and warn about rules the database does not enforce::

    repeats = await graph.duplicates("Engine", ("serial",))           # Duplicates(values=14, nodes=31)
    missing = await graph.violations("Engine", "serial", ValueRule(kind="missing"))

And it reads a label's values back, sampled, to say what kind they are, and
which labels each relationship type joins, for a model drafted from the data
and for drift::

    profiles = await graph.profile("airport", ("code", "runways"))   # ValueProfile per key
    joins = await graph.joins(["route"])                              # Join(type, source, target)
    codes = await graph.distinct_values("airport", "code")            # for an anchor stitch's match count

A QueryPlan reaches the database only as a ``CompiledQuery``: Cypher text with
``$params`` that a Cypher connector runs, or a ``Match`` (the plan resolved to
labels, types and keys) that a Gremlin connector builds its traversal from::

    found = await graph.run_compiled(compiled)    # Subgraph
    plan = await graph.explain(compiled)          # ExplainPlan

Every read of data for a person runs inside a ``Scope`` (a World compiled to
database names): only the labels and relationship types it names, filtered, are
there, as a virtual subgraph. Gremlin applies it as ``SubgraphStrategy``, Cypher
as conditions on every node and relationship. Without a Scope, a read sees the
whole graph::

    nodes = await graph.sample("airport", 25, scope)
    found = await graph.neighbours(node_id, 25, scope)   # empty when the node is outside

A model's records are read and written by their key, each method doing one
thing; the caller knows from ``values_by_keys`` which rows are new::

    page = await graph.list_records("airport", "code", {"country": "DE"}, after="BER", limit=25)
    held = await graph.values_by_keys("airport", "code", ["BER", "AAL"])       # {"BER": {...}}
    await graph.create_nodes("airport", [{"code": "AAL", "city": "Aalborg"}])
    await graph.update_nodes("airport", "code", [NodeUpdate(key="BER", set={"elevation": 157}, unset=["iata"])])
    await graph.delete_nodes("airport", "code", ["AAL"])                       # with every edge on them

Each contract method is labelled with its tool (``tools.py``); a protocol base or
vendor that implements it adds no label of its own.
"""

import re
from abc import abstractmethod
from datetime import date, datetime, time, timedelta
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from invana.backend.connectors.base import Connector
from invana.backend.connectors.manifest import Capability
from invana.backend.connectors.sources.graph.tools import (
    CREATE_RECORDS,
    DELETE_RECORDS,
    LIST_INDEXES,
    PROFILE_DATA,
    READ_RECORDS,
    READ_SCHEMA,
    RUN_QUERY_PLAN,
    UPDATE_RECORDS,
)
from invana.backend.connectors.stats import Figure, Stats
from invana.backend.connectors.tools import tool
from invana.backend.core.errors import ValidationFailed

MAX_LIMIT = 200
PROPERTY_SAMPLE = 100
PROFILE_SAMPLE = 2000
ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
ISO_DATETIME = re.compile(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}.*")
ValueType = Literal["int", "float", "string", "bool", "date", "datetime", "other"]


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


FilterOp = Literal["eq", "ne", "lt", "lte", "gt", "gte", "in", "contains"]


class MatchFilter(BaseModel):
    """A condition on one stored key; every value is passed as a parameter.

    ``any_of`` holds the same bound in other stored forms, any one of which may
    satisfy ``op``; ``or_missing`` lets an element without the key pass. A
    ``text`` filter is a time bound: ``value`` is its ISO 8601 text and ``any_of``
    its native forms. Cypher compares ``toString(key)`` with the text alone, since
    some databases refuse to compare a date with a string; Gremlin tries each
    form. ``outside`` takes ``[low, high]`` and holds for values at or below low,
    or at or above high (a box across the antimeridian).
    """

    key: str
    op: FilterOp | Literal["outside"]
    value: Any
    any_of: list[Any] = []
    or_missing: bool = False
    text: bool = False

    @property
    def values(self) -> list[Any]:
        """``value`` and every other form of it."""
        return [self.value, *self.any_of]


class MatchAll(BaseModel):
    """A group that holds when every one of its conditions holds."""

    all: list[MatchCondition]


class MatchAny(BaseModel):
    """A group that holds when at least one of its conditions holds."""

    any: list[MatchCondition]


MatchCondition = MatchFilter | MatchAll | MatchAny  # a leaf, or a group of conditions
MatchAll.model_rebuild()
MatchAny.model_rebuild()


class ScopeRule(BaseModel):
    """A label or relationship type inside a Scope, and the conditions its elements must pass, joined by AND."""

    name: str
    where: list[MatchCondition] = []


class Scope(BaseModel):
    """A World compiled to database names: an element is inside when a rule names it and its conditions hold.

    ``members`` holds a neighbourhood's nodes by the database's own ids, as its queries return them: a node is inside
    only when it is one of them. ``None`` is a World with no neighbourhood.
    """

    nodes: list[ScopeRule]
    edges: list[ScopeRule]
    members: list[Any] | None = None

    def node_rule(self, label: str) -> ScopeRule | None:
        """The rule for ``label``, if the Scope has one."""
        return next((r for r in self.nodes if r.name == label), None)

    def edge_rule(self, type_: str) -> ScopeRule | None:
        """The rule for relationship type ``type_``, if the Scope has one."""
        return next((r for r in self.edges if r.name == type_), None)


class Neighbourhood(BaseModel):
    """A World's neighbourhood in database names: the seed nodes, and the steps that reach its other members."""

    seed: ScopeRule  # the seed label and the condition a seed holds
    via: list[str]  # the relationship types a step may take
    direction: Literal["out", "in", "both"]
    hops: int  # 0 reads the seeds alone


class MatchNode(BaseModel):
    """Nodes of a type, filtered: its labels are its own and its subtypes'."""

    labels: list[str]
    where: list[MatchFilter] = []


class MatchHop(BaseModel):
    """One step from the previous node: along a relationship type, or across an anchor's key pair."""

    type: str | None = None  # the relationship type; None for an anchor
    direction: Literal["out", "in", "both"] = "out"
    node: MatchNode
    edge_where: list[MatchFilter] = []  # filters on the relationship crossed; none for an anchor
    anchor: tuple[str, str] | None = None  # (key on the previous node, key on this one)
    fold: bool = False  # an anchor compared case-insensitively


class Match(BaseModel):
    """A QueryPlan resolved to database names: a start, up to three hops, and how many paths to return."""

    start: MatchNode
    hops: list[MatchHop] = []
    limit: int = 25
    scope: Scope | None = None  # None reads the whole database (an admin's diagnostic only)


class MatchGroup(BaseModel):
    """What an aggregate groups by: a stored key on the node at path position ``at``, a date cut to its day."""

    at: int
    key: str
    day: bool = False  # a date or datetime key: the database groups by its day, the engine rolls it up


class MatchMeasure(BaseModel):
    """One measure of an aggregate, over a stored key on the node at ``at`` (none for ``count``)."""

    name: str
    fn: Literal["count", "sum", "avg", "min", "max"]
    at: int = 0
    key: str | None = None


class MatchAggregate(BaseModel):
    """An aggregate resolved to database names: the group, and the measures, over every path the match finds."""

    group: MatchGroup | None = None
    measures: list[MatchMeasure]

    def columns(self) -> list[tuple[str, MatchMeasure | None, bool]]:
        """What a Gremlin aggregate runs, each a ``(column, measure, counted)``: the paths per group first, which names
        the groups; then each measure's value, and an ``avg``'s values counted. Gremlin reduces one thing per group."""
        found: list[tuple[str, MatchMeasure | None, bool]] = [("#paths", None, False)]
        for m in self.measures:
            if m.fn != "count":
                found.append((m.name, m, False))
            if m.fn == "avg":
                found.append((f"{m.name}#n", m, True))
        return found


class CompiledQuery(BaseModel):
    """What a QueryPlan compiler hands a connector; the only query a connector runs."""

    protocol: Literal["cypher", "gremlin"]
    text: str  # Cypher with $params, or the traversal rendered for people
    params: dict[str, Any] = {}
    match: Match
    aggregate: MatchAggregate | None = None  # set when the query is an aggregate's
    world_lines: list[int] = []  # 1-based lines of text the World's Scope added
    world_params: list[str] = []  # names in params the World's Scope added


class ExplainStep(BaseModel):
    """One operator of the database's plan."""

    operator: str
    estimated_rows: float | None = None
    actual_rows: int | None = None
    index: str | None = None  # the index it used, if any


class Advice(BaseModel):
    """An index worth adding: a filtered property the database scanned for, with none declared on it."""

    model: str
    type: str  # the node type that declares the property
    property: str
    index: Literal["range", "text"]


class ExplainPlan(BaseModel):
    """The database's plan for a compiled query, normalised, and what to look at."""

    steps: list[ExplainStep]
    warnings: list[str] = []
    advice: list[Advice] = []


def scan_warnings(steps: list[ExplainStep], filtered: bool) -> list[str]:
    """A label scan under a filter, with no index used anywhere, is worth an index."""
    scans = [s for s in steps if "scan" in s.operator.lower()]
    if filtered and scans and not any(s.index for s in steps):
        return [f"{scans[0].operator}: the filter reads every node of the label; an index on it would help."]
    return []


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


class ValueProfile(BaseModel):
    """What a sample of one key's values holds."""

    key: str
    types: dict[ValueType, int]  # each type seen, and how many values had it
    distinct: int
    empty: int  # absent, null or empty text
    sampled: int  # nodes read


class EdgeCount(BaseModel):
    """How many edges of one type a node has in one direction, and the label at their other end."""

    type: str
    direction: Literal["out", "in"]
    other: str  # the label at the other end
    count: int


class NodeUpdate(BaseModel):
    """Values to set and to remove on the node holding ``key`` (its key value)."""

    key: Any
    set: dict[str, Any] = {}
    unset: list[str] = []


class EdgeRow(BaseModel):
    """An edge named by its two ends' key values, with the values to write, set or remove.

    Where several edges of the type join the two, ``stamped`` names one; without it, an update or a delete is of all.
    """

    source: Any  # the key value of the node it leaves
    target: Any  # the key value of the node it reaches
    values: dict[str, Any] = {}  # for create
    set: dict[str, Any] = {}  # for update
    unset: list[str] = []  # for update
    stamped: tuple[str, int] | None = None  # for update, delete: the ``_inv_load_id`` and ``_inv_row`` it holds


class Search(BaseModel):
    """Text that any one of ``keys`` contains, as written (case-sensitive), on string values."""

    keys: list[str]
    text: str


class Deleted(BaseModel):
    """What a delete removed."""

    nodes: int
    edges: int


class End(BaseModel):
    """One end of an edge type: the label of its nodes and the key that names them."""

    model_config = ConfigDict(frozen=True)

    label: str
    key: str


class Join(BaseModel):
    """A relationship type and the labels at its ends."""

    model_config = ConfigDict(frozen=True)

    type: str
    source: str
    target: str


KINDS: tuple[tuple[type, ValueType], ...] = (
    (bool, "bool"),  # before int: a bool is an int in Python
    (int, "int"),
    (float, "float"),
    (datetime, "datetime"),  # before date: a datetime is a date
    (date, "date"),
)
DRIVER_TEMPORALS: dict[str, ValueType] = {"Date": "date", "DateTime": "datetime", "LocalDateTime": "datetime"}


def value_type(value: Any) -> ValueType:
    """The kind of one stored value; a driver's own date or time, or ISO 8601 text, is a date or datetime."""
    if isinstance(value, str):
        if ISO_DATE.fullmatch(value):
            return "date"
        return "datetime" if ISO_DATETIME.fullmatch(value) else "string"
    for kind, name in KINDS:
        if isinstance(value, kind):
            return name
    return DRIVER_TEMPORALS.get(type(value).__name__, "other")


def summarise(keys: tuple[str, ...], rows: list[dict[str, Any]]) -> list[ValueProfile]:
    """A ``ValueProfile`` per key from sampled rows of ``{key: value}``; a list value counts each element."""
    profiles = []
    for key in keys:
        types: dict[ValueType, int] = {}
        seen: set[str] = set()
        empty = 0
        for row in rows:
            value = row.get(key)
            if value is None or value in ("", []):
                empty += 1
                continue
            for one in value if isinstance(value, list) else [value]:
                kind = value_type(one)
                types[kind] = types.get(kind, 0) + 1
            seen.add(repr(value))
        profiles.append(ValueProfile(key=key, types=types, distinct=len(seen), empty=empty, sampled=len(rows)))
    return profiles


class AppliedChanges(BaseModel):
    """What a schema service's ``apply`` did: the changes applied, and the one that failed with its reason."""

    applied: list[IndexChange]
    failed: IndexChange | None = None
    error: str | None = None


def plain(value: Any) -> Any:
    """Turn a driver value into JSON: lists and dicts recurse, times become ISO text, a geographic point becomes
    ``{"lat", "lon"}``, the rest becomes a string."""
    if value is None or isinstance(value, bool | int | float | str):
        return value
    if getattr(value, "srid", None) is not None and len(value) >= 2:  # the neo4j driver's point: (x, y[, z])
        return {"lat": float(value[1]), "lon": float(value[0])}
    if isinstance(value, list | tuple | set):
        return [plain(v) for v in value]
    if isinstance(value, dict):
        return {str(k): plain(v) for k, v in value.items()}
    if isinstance(value, timedelta):
        return value.total_seconds()
    iso = value.isoformat if isinstance(value, datetime | date | time) else getattr(value, "iso_format", None)
    return iso() if callable(iso) else str(value)  # iso_format: the neo4j driver's own temporal types


class GraphConnector(Connector):
    """A graph database: its schema, samples of a label, and a node's neighbours."""

    @tool(READ_SCHEMA)
    @abstractmethod
    async def schema(self) -> GraphSchema:
        """Every node label and relationship type, with counts and property keys."""

    @tool(READ_RECORDS)
    @abstractmethod
    async def sample(self, label: str, limit: int, scope: Scope | None = None) -> list[Node]:
        """Up to ``limit`` nodes with ``label``, inside ``scope`` when given."""

    @tool(READ_RECORDS)
    @abstractmethod
    async def neighbours(
        self,
        node_id: str,
        limit: int,
        scope: Scope | None = None,
        *,
        via: str | None = None,
        direction: Literal["out", "in", "both"] = "both",
        skip: int = 0,
    ) -> Subgraph:
        """The node, its neighbours along up to ``limit`` edges after the first ``skip``, and those edges.

        ``via`` keeps one relationship type, ``direction`` one way along it; inside ``scope`` when given.
        Empty when ``scope`` leaves the node out.
        """

    @tool(READ_RECORDS)
    @abstractmethod
    async def neighbour_counts(self, node_id: str, scope: Scope | None = None) -> list[EdgeCount] | None:
        """Per relationship type and direction, how many edges the node has, by the label at the other end.

        Counted inside ``scope`` when given, both ends; ``None`` when the node is not there.
        """

    @tool(READ_RECORDS)
    @abstractmethod
    async def neighbourhood_ids(self, neighbourhood: Neighbourhood, scope: Scope, cap: int) -> list[Any]:
        """The database ids of the seeds and every node they reach in at most ``hops`` steps, at most ``cap`` + 1.

        Every node and relationship on the way is inside ``scope``, so a step through what it leaves out is not
        taken; one id past ``cap`` says there are more.
        """

    @tool(PROFILE_DATA)
    @abstractmethod
    async def profile(self, label: str, keys: tuple[str, ...]) -> list[ValueProfile]:
        """A ``ValueProfile`` per key, from up to ``PROFILE_SAMPLE`` nodes of ``label``."""

    @tool(PROFILE_DATA)
    @abstractmethod
    async def joins(self, types: list[str]) -> list[Join]:
        """Which labels each relationship type joins, from up to ``PROFILE_SAMPLE`` relationships per type."""

    @tool(PROFILE_DATA)
    @abstractmethod
    async def distinct_values(self, label: str, key: str) -> list[Any]:
        """Up to ``PROFILE_SAMPLE`` distinct values of ``key`` on ``label``, as plain JSON values."""

    @tool(PROFILE_DATA)
    @abstractmethod
    async def duplicates(self, label: str, keys: tuple[str, ...]) -> Duplicates:
        """How many value combinations of ``keys`` repeat among the ``label`` nodes holding every key."""

    @tool(PROFILE_DATA)
    @abstractmethod
    async def violations(self, label: str, key: str, rule: ValueRule) -> int:
        """How many ``label`` nodes break ``rule`` on ``key``; a node without the key breaks only ``missing``."""

    @tool(READ_RECORDS)
    @abstractmethod
    async def list_records(
        self,
        label: str,
        key: str,
        where: dict[str, Any] | None = None,
        *,
        after: Any = None,
        before: Any = None,
        limit: int = 25,
        scope: Scope | None = None,
        search: Search | None = None,
    ) -> list[Node]:
        """Up to ``limit`` nodes of ``label`` holding ``key``, in ``key`` order, after or before a key value.

        ``where`` is property → value, every one equal; ``search`` is text one of its keys contains.
        ``before`` returns the page that ends just before it, still in ascending order.
        """

    @tool(READ_RECORDS)
    @abstractmethod
    async def count_records(
        self,
        label: str,
        key: str,
        where: dict[str, Any] | None = None,
        *,
        scope: Scope | None = None,
        search: Search | None = None,
    ) -> int:
        """How many nodes ``list_records`` pages over; exact, counted in the database."""

    @tool(READ_RECORDS)
    @abstractmethod
    async def count_edge_type(self, type_: str, source: str, target: str, *, scope: Scope | None = None) -> int:
        """How many ``type_`` edges run from a ``source`` node to a ``target`` node; exact, counted in the database.

        With ``scope``, only edges inside it whose two ends are inside it too.
        """

    @tool(READ_RECORDS)
    @abstractmethod
    async def count_anchor_matches(
        self, from_label: str, from_key: str, to_label: str, to_key: str, *, case_insensitive: bool = False
    ) -> int:
        """How many ``from_label`` nodes hold a ``from_key`` value that some ``to_label`` node holds as ``to_key``.

        What an anchor joins, counted in the database and exact: every node on both sides is read, none
        sampled. Each ``from_label`` node counts once, however many ``to_label`` nodes it matches. Values
        compare as the database compares them; with ``case_insensitive``, text compares lower-cased on both
        sides and every other value as it is. A node without the key, or holding null, never matches.
        """

    @tool(READ_RECORDS)
    @abstractmethod
    async def values_by_keys(self, label: str, key: str, values: list[Any]) -> dict[Any, dict[str, Any]]:
        """Key value → every stored property, for the nodes of ``label`` holding those key values."""

    @tool(READ_RECORDS)
    @abstractmethod
    async def edges_by_ends(
        self, type_: str, source: End, target: End, pairs: list[tuple[Any, Any]]
    ) -> dict[tuple[Any, Any], list[dict[str, Any]]]:
        """(source key, target key) → the stored properties of each ``type_`` edge joining them; a pair none joins
        is left out. Invana makes one edge of a type between two nodes; a database may hold several."""

    @tool(READ_RECORDS)
    @abstractmethod
    async def edges_on(
        self, type_: str, source: End, target: End, values: list[Any], side: Literal["source", "target"]
    ) -> list[EdgeRow]:
        """Every ``type_`` edge whose ``side`` end holds one of ``values`` as its key, in (source, target) order.

        Each is an ``EdgeRow``: both ends' key values, and every stored property as ``values``.
        """

    @tool(READ_RECORDS)
    @abstractmethod
    async def count_edges(self, label: str, key: str, values: list[Any]) -> int:
        """How many edges are on the nodes of ``label`` holding those key values, each edge once."""

    @tool(READ_RECORDS)
    @abstractmethod
    async def edge_counts(self, label: str, key: str, value: Any) -> list[EdgeCount]:
        """Per relationship type and direction, how many edges the node has, by the label at the other end."""

    @tool(CREATE_RECORDS)
    @abstractmethod
    async def create_nodes(self, label: str, rows: list[dict[str, Any]]) -> int:
        """Create one node of ``label`` per row of property → value; how many were created.

        The caller checks the key first: a key value already held fails on a uniqueness constraint, or
        makes a second node where the database has none.
        """

    @tool(CREATE_RECORDS)
    @abstractmethod
    async def create_edges(self, type_: str, source: End, target: End, rows: list[EdgeRow]) -> list[EdgeRow]:
        """Create one ``type_`` edge per row between the two nodes it names; the rows whose ends are missing."""

    @tool(UPDATE_RECORDS)
    @abstractmethod
    async def update_nodes(self, label: str, key: str, rows: list[NodeUpdate]) -> list[Any]:
        """Set and remove values on existing nodes; the key values not found."""

    @tool(UPDATE_RECORDS)
    @abstractmethod
    async def update_edges(self, type_: str, source: End, target: End, rows: list[EdgeRow]) -> list[EdgeRow]:
        """Set and remove values on the existing ``type_`` edges each row names; the rows not found."""

    @tool(DELETE_RECORDS)
    @abstractmethod
    async def delete_nodes(self, label: str, key: str, values: list[Any]) -> Deleted:
        """Delete the nodes holding those key values and every edge on them."""

    @tool(DELETE_RECORDS)
    @abstractmethod
    async def delete_edges(self, type_: str, source: End, target: End, rows: list[EdgeRow]) -> Deleted:
        """Delete the ``type_`` edges each row names."""

    @tool(RUN_QUERY_PLAN)
    @abstractmethod
    async def run_compiled(self, compiled: CompiledQuery) -> Subgraph:
        """The nodes and edges on every path ``compiled`` finds, each once."""

    @tool(RUN_QUERY_PLAN)
    @abstractmethod
    async def run_aggregate_compiled(self, compiled: CompiledQuery) -> list[dict[str, Any]]:
        """The partial answer of an aggregate, a row per group: ``group`` (null when ungrouped) and, per measure, its
        ``name`` and, for ``sum`` and ``avg``, ``name + "#n"``, the values counted (0: it had none)."""

    @tool(RUN_QUERY_PLAN)
    @abstractmethod
    async def explain(self, compiled: CompiledQuery) -> ExplainPlan:
        """The database's plan for ``compiled``, run once to count rows where the database can."""

    async def stats(self) -> Stats:
        """Nodes, relationships, labels and types from ``schema()``; indexes and constraints when it manages them.

        ``store_bytes`` is left out: a vendor whose database says how much it stores adds it.
        """
        held = await self.schema()
        figures = [
            Figure(key="nodes", label="Nodes", value=sum(label.count for label in held.node_labels)),
            Figure(key="relationships", label="Relationships", value=sum(t.count for t in held.relationship_types)),
            Figure(key="labels", label="Labels", value=len(held.node_labels)),
            Figure(key="relationship_types", label="Relationship types", value=len(held.relationship_types)),
        ]
        if Capability.INDEXES in self.manifest.capabilities:
            found = await self.indexes()
            unique = sum(1 for i in found if i.kind is IndexKind.UNIQUE)
            figures += [
                Figure(key="indexes", label="Indexes", value=len(found) - unique),
                Figure(key="constraints", label="Constraints", value=unique, caption="unique"),
            ]
        return Stats(figures=figures)

    @tool(LIST_INDEXES)
    async def indexes(self) -> list[IndexInfo]:
        """Every index and uniqueness constraint on node labels. A connector that cannot manage them refuses."""
        raise ValidationFailed(f"{self.manifest.title} does not manage indexes through Invana.")
