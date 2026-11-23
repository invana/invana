"""``GremlinConnector``: graph databases behind a Gremlin Server.

Needs the ``invana[gremlin]`` extra (``gremlinpython``). The driver blocks, so
every traversal runs in a worker thread. Ids are returned as strings; a vendor
whose ids are not numbers or strings overrides ``parse_id``.
"""

import asyncio
from collections.abc import Callable
from typing import Any

from gremlin_python.driver.driver_remote_connection import DriverRemoteConnection
from gremlin_python.driver.protocol import GremlinServerError
from gremlin_python.process.anonymous_traversal import traversal
from gremlin_python.process.graph_traversal import GraphTraversal, GraphTraversalSource, __
from gremlin_python.process.strategies import SubgraphStrategy
from gremlin_python.process.traversal import Column, P, T, TextP
from pydantic import BaseModel, Field, SecretStr

from invana.backend.connectors.sources.graph.base import (
    PROFILE_SAMPLE,
    PROPERTY_SAMPLE,
    CompiledQuery,
    Duplicates,
    Edge,
    ExplainPlan,
    ExplainStep,
    GraphConnector,
    GraphSchema,
    Join,
    LabelInfo,
    Match,
    MatchFilter,
    MatchNode,
    Node,
    Scope,
    ScopeRule,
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
    traversal_source: str = Field(default="g", title="Traversal source")
    username: str | None = Field(default=None, title="Username", description="Only if the server asks for one.")
    password: SecretStr | None = Field(default=None, title="Password")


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


def _has(t: GraphTraversal, where: list[MatchFilter]) -> GraphTraversal:
    for f in where:
        t = t.or_(__.has(f.key, _predicate(f)), __.has_not(f.key)) if f.or_missing else t.has(f.key, _predicate(f))
    return t


def _filtered(t: GraphTraversal, node: MatchNode) -> GraphTraversal:
    return _has(t.has_label(node.label), node.where)


def _rules(rules: list[ScopeRule]) -> GraphTraversal:
    if not rules:
        return __.not_(__.identity())
    return __.or_(*(_has(__.has_label(r.name), r.where) for r in rules))


def scoped(g: GraphTraversalSource, scope: Scope | None) -> GraphTraversalSource:
    """``g`` seeing only what ``scope`` holds, through ``SubgraphStrategy``; all of it when there is none."""
    if scope is None:
        return g
    return g.with_strategies(SubgraphStrategy(vertices=_rules(scope.nodes), edges=_rules(scope.edges)))


def _key(key: str, fold: bool) -> GraphTraversal:
    return __.values(key).to_lower() if fold else __.values(key)


def traverse(g: GraphTraversalSource, match: Match) -> tuple[GraphTraversal, list[str]]:
    """The traversal a resolved plan stands for, and the step names it selects (``n0``, ``r1``, ``n1``, …).

    Values reach the server as bytecode arguments, never as query text.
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
        edges = {"out": t.out_e, "in": t.in_e, "both": t.both_e}[hop.direction](hop.type).as_(f"r{i}")
        ends = {"out": edges.in_v, "in": edges.out_v, "both": edges.other_v}[hop.direction]()
        t = _filtered(ends, hop.node).as_(f"n{i}")
        names += [f"r{i}", f"n{i}"]
    return t.limit(match.limit), names


def _selected(t: GraphTraversal, names: list[str]) -> GraphTraversal:
    t = t.select(*names) if len(names) > 1 else t.select(names[0])
    for name in names:
        t = t.by(__.element_map()) if name.startswith("n") else t.by(edge_fields(__.identity()))
    return t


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

    async def sample(self, label: str, limit: int) -> list[Node]:
        elements = await self.run(lambda g: g.V().has_label(label).limit(limit).element_map().to_list())
        return [to_node(e) for e in elements]

    async def neighbours(self, node_id: str, limit: int) -> Subgraph:
        vid = self.parse_id(node_id)

        def read(g: GraphTraversalSource) -> Subgraph:
            start = g.V(vid).element_map().to_list()
            if not start:
                return Subgraph(nodes=[], edges=[])
            edges = edge_fields(g.V(vid).both_e().limit(limit)).to_list()
            others = g.V(vid).both_e().limit(limit).other_v().dedup().element_map().to_list()
            nodes = {n.id: n for n in [to_node(start[0]), *map(to_node, others)]}
            return Subgraph(nodes=list(nodes.values()), edges=[to_edge(e) for e in edges])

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

    async def scoped_nodes(self, scope: Scope, label: str, limit: int) -> list[Node]:
        def read(g: GraphTraversalSource) -> list[Node]:
            found = scoped(g, scope).V().has_label(label).limit(limit).element_map().to_list()
            return [to_node(n) for n in found]

        return await self.run(read)

    async def scoped_neighbours(self, scope: Scope, node_id: str, limit: int) -> Subgraph:
        vid = self.parse_id(node_id)

        def read(g: GraphTraversalSource) -> Subgraph:
            s = scoped(g, scope)
            start = s.V(vid).element_map().to_list()
            if not start:
                return Subgraph(nodes=[], edges=[])
            edges = edge_fields(s.V(vid).both_e().limit(limit)).to_list()
            others = s.V(vid).both_e().limit(limit).other_v().dedup().element_map().to_list()
            nodes = {n.id: n for n in [to_node(start[0]), *map(to_node, others)]}
            return Subgraph(nodes=list(nodes.values()), edges=[to_edge(e) for e in edges])

        return await self.run(read)
