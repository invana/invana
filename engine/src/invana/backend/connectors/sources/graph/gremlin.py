"""``GremlinConnector``: graph databases behind a Gremlin Server.

Needs the ``invana[gremlin]`` extra (``gremlinpython``). The driver blocks, so
every traversal runs in a worker thread. Ids are returned as strings; a vendor
whose ids are not numbers or strings overrides ``parse_id``.
"""

import asyncio
from collections.abc import Callable
from typing import Any, Literal

from gremlin_python.driver.driver_remote_connection import DriverRemoteConnection
from gremlin_python.driver.protocol import GremlinServerError
from gremlin_python.process.anonymous_traversal import traversal
from gremlin_python.process.graph_traversal import GraphTraversal, GraphTraversalSource, __
from gremlin_python.process.strategies import SubgraphStrategy
from gremlin_python.process.traversal import Cardinality, Column, Order, P, T, TextP
from pydantic import BaseModel, Field, SecretStr

from invana.backend.connectors.sources.graph.base import (
    PROFILE_SAMPLE,
    PROPERTY_SAMPLE,
    CompiledQuery,
    Deleted,
    Duplicates,
    Edge,
    EdgeCount,
    EdgeRow,
    End,
    ExplainPlan,
    ExplainStep,
    GraphConnector,
    GraphSchema,
    Join,
    LabelInfo,
    Match,
    MatchAggregate,
    MatchAll,
    MatchAny,
    MatchCondition,
    MatchFilter,
    MatchMeasure,
    MatchNode,
    Neighbourhood,
    Node,
    NodeUpdate,
    Scope,
    ScopeRule,
    Search,
    Subgraph,
    ValueProfile,
    ValueRule,
    plain,
    summarise,
)
from invana.backend.core.errors import SourceRefused, SourceUnavailable


class GremlinConnectionSettings(BaseModel):
    """Where a Gremlin Server is, and how to sign in to it."""

    url: str = Field(title="URL", description="ws://host:8182/gremlin")
    traversal_source: str = Field(
        default="g", title="Traversal source", description="The graph's name on the server; g unless it serves several."
    )
    username: str | None = Field(default=None, title="Username", description="Only if the server asks for one.")
    password: SecretStr | None = Field(default=None, title="Password", description="Only with a username.")


def to_node(element: dict[Any, Any]) -> Node:
    """Convert a vertex ``elementMap()``."""
    properties = {str(k): plain(v) for k, v in element.items() if k not in (T.id, T.label)}
    return Node(id=str(element[T.id]), labels=[element[T.label]], properties=properties)


def edge_fields(edges: GraphTraversal) -> GraphTraversal:
    """Read edges as plain fields, their ids made strings by the server.

    Not ``elementMap()``: some servers' edge ids are custom types the driver
    cannot read (JanusGraph's ``RelationIdentifier``), and a string id never is.
    """
    return (
        edges.project("id", "type", "source", "target", "properties")
        .by(__.id_().as_string())
        .by(__.label())
        .by(__.out_v().id_().as_string())
        .by(__.in_v().id_().as_string())
        .by(__.value_map())
    )


def to_edge(fields: dict[str, Any]) -> Edge:
    """Convert an edge read by ``edge_fields``."""
    return Edge(
        id=fields["id"],
        type=fields["type"],
        source=fields["source"],
        target=fields["target"],
        properties={str(k): plain(v) for k, v in fields["properties"].items()},
    )


OPS: dict[str, Callable[[Any], Any]] = {
    "eq": P.eq,
    "ne": P.neq,
    "lt": P.lt,
    "lte": P.lte,
    "gt": P.gt,
    "gte": P.gte,
    "in": lambda values: P.within(*values),
    "contains": TextP.containing,
}


def _predicate(f: MatchFilter) -> Any:
    def one(value: Any) -> Any:
        if f.op == "outside":
            low, high = value
            return P.lte(low).or_(P.gte(high))
        return OPS[f.op](value)

    found = one(f.value)
    for value in f.any_of:
        found = found.or_(one(value))
    return found


def _condition(c: MatchCondition) -> GraphTraversal:
    """``c`` as an anonymous traversal that lets an element through when it holds."""
    if isinstance(c, MatchAll):
        return __.and_(*map(_condition, c.all))
    if isinstance(c, MatchAny):
        return __.or_(*map(_condition, c.any))
    return __.or_(__.has(c.key, _predicate(c)), __.has_not(c.key)) if c.or_missing else __.has(c.key, _predicate(c))


def _has(t: GraphTraversal, where: list[MatchCondition]) -> GraphTraversal:
    """``t`` kept to the elements every one of ``where`` holds for; a plain leaf is a ``has`` step, which an index
    can serve."""
    for c in where:
        t = t.has(c.key, _predicate(c)) if isinstance(c, MatchFilter) and not c.or_missing else t.and_(_condition(c))
    return t


def _filtered(t: GraphTraversal, node: MatchNode) -> GraphTraversal:
    return _has(t.has_label(*node.labels), node.where)


def _rules(rules: list[ScopeRule]) -> GraphTraversal:
    if not rules:
        return __.not_(__.identity())
    return __.or_(*(_has(__.has_label(r.name), r.where) for r in rules))


def scoped(g: GraphTraversalSource, scope: Scope | None) -> GraphTraversalSource:
    """``g`` seeing only what ``scope`` holds, through ``SubgraphStrategy``; all of it when there is none."""
    if scope is None:
        return g
    vertices = _rules(scope.nodes)
    if scope.members is not None:
        vertices = __.has_id(P.within(*scope.members)).and_(vertices)
    return g.with_strategies(SubgraphStrategy(vertices=vertices, edges=_rules(scope.edges)))


ALONG = {"out": ("out_e", "in_v"), "in": ("in_e", "out_v"), "both": ("both_e", "other_v")}  # edge step, end step
BATCH = 100  # rows in one write traversal, which travels as bytecode
# A write ends in ``count().next()``, never ``iterate()``: gremlinpython 3.8 sends ``iterate()`` as a ``discard()``
# step that servers before TinkerPop 3.8 (JanusGraph, ArcadeDB) refuse.


def _batches[R](rows: list[R]) -> list[list[R]]:
    return [rows[i : i + BATCH] for i in range(0, len(rows), BATCH)]


def _set(t: GraphTraversal, values: dict[str, Any], *, vertex: bool) -> GraphTraversal:
    """Set each value on the element ``t`` is at; a vertex keeps one value per key."""
    for name, value in values.items():
        t = t.property(Cardinality.single, name, value) if vertex else t.property(name, value)
    return t


def _changed(t: GraphTraversal, values: dict[str, Any], removed: list[str], *, vertex: bool) -> GraphTraversal:
    """``t`` with ``values`` set and the ``removed`` properties dropped."""
    t = _set(t, values, vertex=vertex)
    return t.side_effect(__.properties(*removed).drop()) if removed else t


def _edge(type_: str, source: End, target: End, row: EdgeRow) -> GraphTraversal:
    """The ``type_`` edges from the node ``row.source`` names to the one ``row.target`` names, or the one stamped."""
    edges = (
        __.V()
        .has(source.label, source.key, row.source)
        .out_e(type_)
        .where(__.in_v().has(target.label, target.key, row.target))
    )
    if row.stamped is None:
        return edges
    return edges.has("_inv_load_id", row.stamped[0]).has("_inv_row", row.stamped[1])


def _key(key: str, fold: bool) -> GraphTraversal:
    return __.values(key).to_lower() if fold else __.values(key)


def traverse(g: GraphTraversalSource, match: Match, *, limited: bool = True) -> tuple[GraphTraversal, list[str]]:
    """The traversal a resolved plan stands for, and the step names it selects (``n0``, ``r1``, ``n1``, …).

    Values reach the server as bytecode arguments, never as query text. An aggregate reads every path, so it
    passes ``limited=False``.
    """
    t = _filtered(scoped(g, match.scope).V(), match.start).as_("n0")
    names = ["n0"]
    for i, hop in enumerate(match.hops, 1):
        if hop.anchor is not None:
            before, this = hop.anchor
            t = _filtered(t.V(), hop.node).as_(f"n{i}")
            t = t.where(f"n{i}", P.eq(f"n{i - 1}")).by(_key(this, hop.fold)).by(_key(before, hop.fold))
            names.append(f"n{i}")
            continue
        edges = _has({"out": t.out_e, "in": t.in_e, "both": t.both_e}[hop.direction](hop.type), hop.edge_where)
        edges = edges.as_(f"r{i}")
        ends = {"out": edges.in_v, "in": edges.out_v, "both": edges.other_v}[hop.direction]()
        t = _filtered(ends, hop.node).as_(f"n{i}")
        names += [f"r{i}", f"n{i}"]
    return (t.limit(match.limit) if limited else t), names


def _selected(t: GraphTraversal, names: list[str]) -> GraphTraversal:
    t = t.select(*names) if len(names) > 1 else t.select(names[0])
    for name in names:
        t = t.by(__.element_map()) if name.startswith("n") else t.by(edge_fields(__.identity()))
    return t


def _reduced(measure: MatchMeasure | None, *, counted: bool, base: GraphTraversal | None = None) -> GraphTraversal:
    """The step reducing paths to ``measure`` (the paths themselves when ``None``); ``counted`` counts its values."""
    t = base if base is not None else __
    if measure is None or measure.fn == "count":
        return t.count()
    t = t.select(f"n{measure.at}").values(measure.key)
    if counted:
        return t.count()
    return {"sum": t.sum_, "avg": t.sum_, "min": t.min_, "max": t.max_}[measure.fn]()


def _joined(aggregate: MatchAggregate, found: dict[str, Any]) -> list[dict[str, Any]]:
    """The columns of an aggregate, each a ``{group: value}`` (a bare value when ungrouped), as one row per group.

    The groups are those the path count names; a measure a group had no value for is null."""
    paths = found["#paths"]
    if aggregate.group is None:
        row: dict[str, Any] = {"group": None}
        for column, _, _ in aggregate.columns():
            row[column] = found[column] if column != "#paths" else None
        return [_named(aggregate, row, paths)]
    rows = []
    for group, count in paths.items():
        row = {"group": group}
        for column, _, _ in aggregate.columns():
            row[column] = count if column == "#paths" else found[column].get(group)
        rows.append(_named(aggregate, row, count))
    return rows


def _named(aggregate: MatchAggregate, row: dict[str, Any], paths: Any) -> dict[str, Any]:
    """``row`` with each ``count`` measure its paths, the shape ``run_aggregate_compiled`` answers."""
    out: dict[str, Any] = {"group": row["group"]}
    for m in aggregate.measures:
        out[m.name] = paths if m.fn == "count" else row.get(m.name)
        if m.fn == "avg":
            out[f"{m.name}#n"] = row.get(f"{m.name}#n") or 0
        elif m.fn == "sum":
            out[f"{m.name}#n"] = 0 if out[m.name] is None else 1  # a sum is absent when nothing was summed
    return out


class GremlinConnector(GraphConnector):
    """A Gremlin Server, read with bytecode traversals."""

    config: GremlinConnectionSettings

    def __init__(self, config: BaseModel) -> None:
        super().__init__(config)
        self._connection: DriverRemoteConnection | None = None
        self._g: GraphTraversalSource | None = None

    def _connect(self) -> None:
        password = self.config.password.get_secret_value() if self.config.password else ""
        self._connection = DriverRemoteConnection(
            self.config.url,
            self.config.traversal_source,
            username=self.config.username or "",
            password=password,
        )
        self._g = traversal().with_(self._connection)

    async def open(self) -> None:
        try:
            await asyncio.to_thread(self._connect)
        except Exception as error:
            raise SourceUnavailable(f"{self.manifest.title} did not answer: {error}") from error

    async def close(self) -> None:
        if self._connection is not None:
            await asyncio.to_thread(self._connection.close)
            self._connection = self._g = None

    async def run[R](self, read: Callable[[GraphTraversalSource], R]) -> R:
        """Run ``read`` against the traversal source in a worker thread.

        A server that answers with an error status is ``SourceRefused``, carrying
        its message; anything else (no connection, a dropped socket) is
        ``SourceUnavailable``.
        """
        if self._g is None:
            await self.open()
        g = self._g
        assert g is not None
        try:
            return await asyncio.to_thread(read, g)
        except GremlinServerError as error:
            raise SourceRefused(f"{self.manifest.title} refused the request: {error}") from error
        except Exception as error:
            raise SourceUnavailable(f"{self.manifest.title} did not answer: {error}") from error

    def parse_id(self, node_id: str) -> Any:
        """Turn an id from the API back into the database's own: digits become an integer."""
        return int(node_id) if node_id.lstrip("-").isdigit() else node_id

    async def version(self) -> str | None:
        await self.run(lambda g: g.inject(1).next())
        return None

    async def schema(self) -> GraphSchema:
        def read(g: GraphTraversalSource) -> GraphSchema:
            # group_count() always returns one map, empty on an empty graph; asking has_next() instead would
            # fetch a whole element, which some servers (JanusGraph) send in types the driver cannot read.
            labels = g.V().group_count().by(T.label).next()
            types = g.E().group_count().by(T.label).next()

            def keys(start: Any, name: str) -> list[str]:
                return sorted(start.has_label(name).limit(PROPERTY_SAMPLE).properties().key().dedup().to_list())

            return GraphSchema(
                node_labels=[LabelInfo(name=n, count=c, properties=keys(g.V(), n)) for n, c in sorted(labels.items())],
                relationship_types=[
                    LabelInfo(name=n, count=c, properties=keys(g.E(), n)) for n, c in sorted(types.items())
                ],
            )

        return await self.run(read)

    async def sample(self, label: str, limit: int, scope: Scope | None = None) -> list[Node]:
        def read(g: GraphTraversalSource) -> list[Node]:
            source = scoped(g, scope) if scope is not None else g
            return [to_node(n) for n in source.V().has_label(label).limit(limit).element_map().to_list()]

        return await self.run(read)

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
        vid = self.parse_id(node_id)
        step, end = ALONG[direction]

        def read(g: GraphTraversalSource) -> Subgraph:
            source = scoped(g, scope) if scope is not None else g
            start = source.V(vid).element_map().to_list()
            if not start:
                return Subgraph(nodes=[], edges=[])

            def along() -> GraphTraversal:  # a step changes its traversal, so one each
                return getattr(source.V(vid), step)(*([via] if via else [])).range_(skip, skip + limit)

            edges = edge_fields(along()).to_list()
            others = getattr(along(), end)().dedup().element_map().to_list()
            nodes = {n.id: n for n in [to_node(start[0]), *map(to_node, others)]}
            return Subgraph(nodes=list(nodes.values()), edges=[to_edge(e) for e in edges])

        return await self.run(read)

    async def neighbour_counts(self, node_id: str, scope: Scope | None = None) -> list[EdgeCount] | None:
        vid = self.parse_id(node_id)

        def read(g: GraphTraversalSource) -> list[EdgeCount] | None:
            source = scoped(g, scope) if scope is not None else g
            if not source.V(vid).count().next():
                return None
            found: list[EdgeCount] = []
            for direction in ("out", "in"):
                step, end = ALONG[direction]
                edges = getattr(source.V(vid), step)()
                grouped = edges.group().by(__.label()).by(getattr(__, end)().label().group_count()).next()
                found += [
                    EdgeCount(type=t, direction=direction, other=o, count=c)
                    for t, ends in sorted(grouped.items())
                    for o, c in sorted(ends.items())
                ]
            return found

        return await self.run(read)

    async def neighbourhood_ids(self, neighbourhood: Neighbourhood, scope: Scope, cap: int) -> list[Any]:
        seed, via = neighbourhood.seed, neighbourhood.via
        step = {"out": __.out, "in": __.in_, "both": __.both}[neighbourhood.direction]

        def read(g: GraphTraversalSource) -> list[Any]:
            seeds = _has(scoped(g, scope).V().has_label(seed.name), seed.where)
            hops = neighbourhood.hops
            reached = seeds.emit().repeat(step(*via)).times(hops) if hops else seeds
            return reached.dedup().limit(cap + 1).id_().to_list()

        return await self.run(read)

    async def profile(self, label: str, keys: tuple[str, ...]) -> list[ValueProfile]:
        def read(g: GraphTraversalSource) -> list[dict[str, Any]]:
            if not keys:
                return [{} for _ in g.V().has_label(label).limit(PROFILE_SAMPLE).id_().to_list()]
            maps = g.V().has_label(label).limit(PROFILE_SAMPLE).value_map(*keys).to_list()
            return [{k: v[0] if isinstance(v, list) and len(v) == 1 else v for k, v in m.items()} for m in maps]

        return summarise(keys, await self.run(read))

    async def joins(self, types: list[str]) -> list[Join]:
        def read(g: GraphTraversalSource) -> list[Join]:
            found: list[Join] = []
            for name in types:
                ends = (
                    g.E()
                    .has_label(name)
                    .limit(PROFILE_SAMPLE)
                    .project("s", "t")
                    .by(__.out_v().label())
                    .by(__.in_v().label())
                    .dedup()
                    .to_list()
                )
                found += [Join(type=name, source=e["s"], target=e["t"]) for e in ends]
            return found

        return await self.run(read)

    async def distinct_values(self, label: str, key: str) -> list[Any]:
        values = await self.run(lambda g: g.V().has_label(label).values(key).dedup().limit(PROFILE_SAMPLE).to_list())
        return [plain(v) for v in values]

    async def duplicates(self, label: str, keys: tuple[str, ...]) -> Duplicates:
        def read(g: GraphTraversalSource) -> list[int]:
            held = g.V().has_label(label)
            combination = __.project(*keys)
            for key in keys:
                held = held.has(key)
                combination = combination.by(key)
            return held.group_count().by(combination).select(Column.values).unfold().is_(P.gt(1)).to_list()

        counts = await self.run(read)
        return Duplicates(values=len(counts), nodes=sum(counts))

    async def violations(self, label: str, key: str, rule: ValueRule) -> int:
        def read(g: GraphTraversalSource) -> int:
            nodes = g.V().has_label(label)
            match rule.kind:
                case "missing":
                    nodes = nodes.not_(__.has(key))
                case "below":
                    nodes = nodes.has(key, P.lt(rule.bound))
                case "above":
                    nodes = nodes.has(key, P.gt(rule.bound))
                case "outside":
                    nodes = nodes.has(key, P.without(rule.values))
            return nodes.count().to_list()[0]

        return await self.run(read)

    # ── records: by their key; a write sends up to BATCH rows in one traversal ──

    def _records(
        self,
        g: GraphTraversalSource,
        label: str,
        key: str,
        where: dict[str, Any] | None,
        scope: Scope | None,
        search: Search | None = None,
    ) -> GraphTraversal | None:
        """The ``label`` nodes holding ``key`` and every ``where`` value; ``None`` when ``scope`` leaves it out."""
        if scope is not None and scope.node_rule(label) is None:
            return None
        t = scoped(g, scope).V().has_label(label).has(key)
        for name, value in (where or {}).items():
            t = t.has(name, value)
        if search is not None and search.keys:
            t = t.or_(*(__.has(k, TextP.containing(search.text)) for k in search.keys))
        return t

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
        def read(g: GraphTraversalSource) -> list[Node]:
            t = self._records(g, label, key, where, scope, search)
            if t is None:
                return []
            order = Order.asc
            if after is not None:
                t = t.has(key, P.gt(after))
            elif before is not None:
                t = t.has(key, P.lt(before))
                order = Order.desc
            nodes = [to_node(n) for n in t.order().by(key, order).limit(limit).element_map().to_list()]
            return nodes[::-1] if order == Order.desc else nodes

        return await self.run(read)

    async def count_records(
        self,
        label: str,
        key: str,
        where: dict[str, Any] | None = None,
        *,
        scope: Scope | None = None,
        search: Search | None = None,
    ) -> int:
        def read(g: GraphTraversalSource) -> int:
            t = self._records(g, label, key, where, scope, search)
            return 0 if t is None else t.count().next()

        return await self.run(read)

    async def count_edge_type(self, type_: str, source: str, target: str, *, scope: Scope | None = None) -> int:
        def read(g: GraphTraversalSource) -> int:
            along = scoped(g, scope).V().has_label(source).out_e(type_)
            return along.where(__.in_v().has_label(target)).count().next()

        return await self.run(read)

    async def count_anchor_matches(
        self, from_label: str, from_key: str, to_label: str, to_key: str, *, case_insensitive: bool = False
    ) -> int:
        def compared(key: str) -> GraphTraversal:
            # text lower-cased, other values as they are: only text compares with "", and toLower throws on the rest
            held = __.values(key)
            return held.choose(__.is_(P.gte("")), __.to_lower(), __.identity()) if case_insensitive else held

        def read(g: GraphTraversalSource) -> int:
            # every to-side value into "vs", folded to one traverser so the second V() runs once
            theirs = g.V().has_label(to_label).flat_map(compared(to_key)).aggregate("vs").fold()
            ours = theirs.V().has_label(from_label).where(compared(from_key).where(P.within("vs")))
            return ours.count().next()

        return await self.run(read)

    async def values_by_keys(self, label: str, key: str, values: list[Any]) -> dict[Any, dict[str, Any]]:
        if not values:
            return {}

        def read(g: GraphTraversalSource) -> list[Node]:
            return [to_node(n) for n in g.V().has_label(label).has(key, P.within(*values)).element_map().to_list()]

        return {n.properties[key]: n.properties for n in await self.run(read)}

    async def edges_by_ends(
        self, type_: str, source: End, target: End, pairs: list[tuple[Any, Any]]
    ) -> dict[tuple[Any, Any], list[dict[str, Any]]]:
        if not pairs:
            return {}
        wanted = set(pairs)

        def read(g: GraphTraversalSource) -> list[dict[str, Any]]:
            return (
                g.V()
                .has_label(source.label)
                .has(source.key, P.within(*{s for s, _ in pairs}))
                .out_e(type_)
                .where(__.in_v().has_label(target.label).has(target.key, P.within(*{t for _, t in pairs})))
                .project("s", "t", "v")
                .by(__.out_v().values(source.key))
                .by(__.in_v().values(target.key))
                .by(__.value_map())
                .to_list()
            )

        found: dict[tuple[Any, Any], list[dict[str, Any]]] = {}
        for f in await self.run(read):
            if (f["s"], f["t"]) in wanted:
                found.setdefault((f["s"], f["t"]), []).append({str(k): plain(v) for k, v in f["v"].items()})
        return found

    async def edges_on(
        self, type_: str, source: End, target: End, values: list[Any], side: Literal["source", "target"]
    ) -> list[EdgeRow]:
        if not values:
            return []

        def read(g: GraphTraversalSource) -> list[dict[str, Any]]:
            if side == "source":
                on = g.V().has_label(source.label).has(source.key, P.within(*values)).out_e(type_)
                edges = on.where(__.in_v().has_label(target.label))
            else:
                on = g.V().has_label(target.label).has(target.key, P.within(*values)).in_e(type_)
                edges = on.where(__.out_v().has_label(source.label))
            return (
                edges.project("s", "t", "v")
                .by(__.out_v().values(source.key))
                .by(__.in_v().values(target.key))
                .by(__.value_map())
                .to_list()
            )

        found = [
            EdgeRow(source=f["s"], target=f["t"], values={str(k): plain(v) for k, v in f["v"].items()})
            for f in await self.run(read)
        ]
        return sorted(found, key=lambda row: (row.source, row.target))

    async def count_edges(self, label: str, key: str, values: list[Any]) -> int:
        if not values:
            return 0
        return await self.run(
            lambda g: g.V().has_label(label).has(key, P.within(*values)).both_e().dedup().count().next()
        )

    async def edge_counts(self, label: str, key: str, value: Any) -> list[EdgeCount]:
        def read(g: GraphTraversalSource) -> list[EdgeCount]:
            found: list[EdgeCount] = []
            for direction in ("out", "in"):
                node = g.V().has_label(label).has(key, value)  # a step changes its traversal, so one each
                edges, other = (node.out_e(), __.in_v()) if direction == "out" else (node.in_e(), __.out_v())
                grouped = edges.group().by(__.label()).by(other.label().group_count()).next()
                found += [
                    EdgeCount(type=t, direction=direction, other=o, count=c)
                    for t, ends in sorted(grouped.items())
                    for o, c in sorted(ends.items())
                ]
            return found

        return await self.run(read)

    async def create_nodes(self, label: str, rows: list[dict[str, Any]]) -> int:
        def write(g: GraphTraversalSource) -> int:
            for batch in _batches(rows):
                t: Any = g
                for row in batch:
                    t = _set(t.add_v(label), row, vertex=True)
                t.count().next()
            return len(rows)

        return await self.run(write) if rows else 0

    def _held(self, g: GraphTraversalSource, end: End, values: list[Any]) -> set[Any]:
        """Which of ``values`` some node of ``end`` holds as its key."""
        found = g.V().has_label(end.label).has(end.key, P.within(*values)).values(end.key).dedup().to_list()
        return set(found)

    def _pairs(self, g: GraphTraversalSource, type_: str, source: End, target: End, rows: list[EdgeRow]) -> set[Any]:
        """The (source, target) key pairs among ``rows`` a ``type_`` edge already joins."""
        found = (
            g.V()
            .has_label(source.label)
            .has(source.key, P.within(*{r.source for r in rows}))
            .out_e(type_)
            .where(__.in_v().has_label(target.label).has(target.key, P.within(*{r.target for r in rows})))
            .project("s", "t")
            .by(__.out_v().values(source.key))
            .by(__.in_v().values(target.key))
            .to_list()
        )
        return {(f["s"], f["t"]) for f in found}

    async def _each_row(self, rows: list[EdgeRow], step: Callable[[EdgeRow], GraphTraversal]) -> None:
        """Run ``step`` once per row, BATCH rows to a traversal, each as a side effect of its own."""

        def write(g: GraphTraversalSource) -> None:
            for batch in _batches(rows):
                t = g.inject(0)
                for row in batch:
                    t = t.side_effect(step(row))
                t.count().next()

        if rows:
            await self.run(write)

    async def create_edges(self, type_: str, source: End, target: End, rows: list[EdgeRow]) -> list[EdgeRow]:
        if not rows:
            return []

        def ends(g: GraphTraversalSource) -> tuple[set[Any], set[Any]]:
            return self._held(g, source, [r.source for r in rows]), self._held(g, target, [r.target for r in rows])

        sources, targets = await self.run(ends)
        ready = [r.source in sources and r.target in targets for r in rows]
        await self._each_row(
            [r for r, ok in zip(rows, ready, strict=True) if ok],
            lambda row: _set(
                __.V()
                .has(source.label, source.key, row.source)
                .as_("a")
                .V()
                .has(target.label, target.key, row.target)
                .add_e(type_)
                .from_("a"),
                row.values,
                vertex=False,
            ),
        )
        return [r for r, ok in zip(rows, ready, strict=True) if not ok]

    async def update_nodes(self, label: str, key: str, rows: list[NodeUpdate]) -> list[Any]:
        if not rows:
            return []
        held = await self.run(lambda g: self._held(g, End(label=label, key=key), [r.key for r in rows]))
        found = [r for r in rows if r.key in held]

        def write(g: GraphTraversalSource) -> None:
            for batch in _batches(found):
                t = g.inject(0)
                for row in batch:
                    t = t.side_effect(_changed(__.V().has(label, key, row.key), row.set, row.unset, vertex=True))
                t.count().next()

        if found:
            await self.run(write)
        return [r.key for r in rows if r.key not in held]

    async def update_edges(self, type_: str, source: End, target: End, rows: list[EdgeRow]) -> list[EdgeRow]:
        if not rows:
            return []
        pairs = await self.run(lambda g: self._pairs(g, type_, source, target, rows))
        found = [r for r in rows if (r.source, r.target) in pairs]
        await self._each_row(
            found, lambda row: _changed(_edge(type_, source, target, row), row.set, row.unset, vertex=False)
        )
        return [r for r in rows if (r.source, r.target) not in pairs]

    async def delete_nodes(self, label: str, key: str, values: list[Any]) -> Deleted:
        if not values:
            return Deleted(nodes=0, edges=0)

        def write(g: GraphTraversalSource) -> Deleted:
            nodes = g.V().has_label(label).has(key, P.within(*values))
            counted = Deleted(nodes=nodes.clone().count().next(), edges=nodes.clone().both_e().dedup().count().next())
            nodes.drop().count().next()
            return counted

        return await self.run(write)

    async def delete_edges(self, type_: str, source: End, target: End, rows: list[EdgeRow]) -> Deleted:
        def write(g: GraphTraversalSource) -> Deleted:
            removed = 0
            for batch in _batches(rows):
                edges = g.inject(0).union(*(_edge(type_, source, target, row) for row in batch))
                removed += edges.clone().count().next()
                edges.drop().count().next()
            return Deleted(nodes=0, edges=removed)

        return await self.run(write) if rows else Deleted(nodes=0, edges=0)

    async def run_compiled(self, compiled: CompiledQuery) -> Subgraph:
        def read(g: GraphTraversalSource) -> list[Any]:
            t, names = traverse(g, compiled.match)
            rows = _selected(t, names).to_list()
            return [row if len(names) > 1 else {names[0]: row} for row in rows]

        nodes: dict[str, Node] = {}
        edges: dict[str, Edge] = {}
        for row in await self.run(read):
            for name, value in row.items():
                if name.startswith("n"):
                    node = to_node(value)
                    nodes.setdefault(node.id, node)
                else:
                    edge = to_edge(value)
                    edges.setdefault(edge.id, edge)
        return Subgraph(nodes=list(nodes.values()), edges=list(edges.values()))

    async def run_aggregate_compiled(self, compiled: CompiledQuery) -> list[dict[str, Any]]:
        aggregate = compiled.aggregate
        assert aggregate is not None

        def read(g: GraphTraversalSource) -> dict[str, Any]:
            found: dict[str, Any] = {}
            for column, measure, counted in aggregate.columns():
                t, _ = traverse(g, compiled.match, limited=False)
                if aggregate.group is not None:
                    at = f"n{aggregate.group.at}"
                    t = t.where(__.select(at).has(aggregate.group.key))
                    by = __.select(at).values(aggregate.group.key)
                    t = t.group().by(by).by(_reduced(measure, counted=counted))
                else:
                    t = _reduced(measure, counted=counted, base=t)
                found[column] = t.next() if aggregate.group is not None else (t.to_list() or [None])[0]
            return found

        return _joined(aggregate, await self.run(read))

    async def explain(self, compiled: CompiledQuery) -> ExplainPlan:
        """The traversal's ``profile()``: each step with the elements it passed on."""

        def read(g: GraphTraversalSource) -> Any:
            t, _ = traverse(g, compiled.match)
            return t.profile().next()

        metrics = await self.run(read)
        found = metrics.get("metrics", []) if isinstance(metrics, dict) else []
        steps = [
            ExplainStep(operator=str(m.get("name", "?")), actual_rows=(m.get("counts") or {}).get("elementCount"))
            for m in found
            if isinstance(m, dict)
        ]
        return ExplainPlan(steps=steps)
