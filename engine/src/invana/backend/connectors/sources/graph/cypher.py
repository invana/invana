"""``CypherConnector``: graph databases spoken to over Bolt with Cypher.

Needs the ``invana[cypher]`` extra (the ``neo4j`` driver). This base uses only
portable Cypher; a vendor subclass replaces what its database does faster, as
``Neo4jConnector`` does with the count store and ``db.labels()``.
"""

from collections.abc import Callable
from typing import Any, Literal

from neo4j import READ_ACCESS, WRITE_ACCESS, AsyncDriver, AsyncGraphDatabase
from neo4j.exceptions import Neo4jError, ServiceUnavailable, SessionExpired
from neo4j.graph import Node as Neo4jNode
from neo4j.graph import Relationship
from neo4j.spatial import WGS84Point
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
    IndexInfo,
    IndexKind,
    Join,
    LabelInfo,
    Neighbourhood,
    Node,
    NodeUpdate,
    Scope,
    Search,
    Subgraph,
    ValueProfile,
    ValueRule,
    plain,
    scan_warnings,
    summarise,
)
from invana.backend.connectors.sources.graph.cypher_text import bind, filters, members, quote, scope_condition
from invana.backend.core.errors import SourceRefused, SourceUnavailable


class CypherConnectionSettings(BaseModel):
    """Where a Bolt database is, and how to sign in to it."""

    uri: str = Field(title="URI", description="bolt://host:7687 or neo4j://host:7687")
    username: str = Field(default="neo4j", title="Username", description="A user that can read; it needs no writes.")
    password: SecretStr = Field(title="Password", description="The user's password.")
    database: str | None = Field(default=None, title="Database", description="Empty for the server's default.")


INDEX_TYPES = {"RANGE": IndexKind.RANGE, "TEXT": IndexKind.TEXT, "POINT": IndexKind.POINT}  # SHOW INDEXES types


def to_node(node: Neo4jNode) -> Node:
    """Convert a driver node."""
    return Node(id=node.element_id, labels=sorted(node.labels), properties=plain(dict(node)))


def to_edge(relationship: Relationship) -> Edge:
    """Convert a driver relationship."""
    assert relationship.start_node is not None and relationship.end_node is not None
    return Edge(
        id=relationship.element_id,
        type=relationship.type,
        source=relationship.start_node.element_id,
        target=relationship.end_node.element_id,
        properties=plain(dict(relationship)),
    )


def _native(value: Any) -> Any:
    """A value as the driver writes it: a ``{"lat", "lon"}`` point becomes a WGS 84 point, in a list too.

    A map cannot be a property value in Cypher, so a two-key ``lat``/``lon`` map is always a point.
    """
    if isinstance(value, dict) and value.keys() == {"lat", "lon"}:
        return WGS84Point((value["lon"], value["lat"]))
    if isinstance(value, list):
        return [_native(v) for v in value]
    return value


def _row(row: EdgeRow) -> dict[str, Any]:
    """The parameters that name ``row``'s edge."""
    load, number = row.stamped or (None, None)
    return {"source": row.source, "target": row.target, "load": load, "row": number}


def _values(values: dict[str, Any]) -> dict[str, Any]:
    """Property → value, each as the driver writes it."""
    return {k: _native(v) for k, v in values.items()}


def _changes(values: dict[str, Any], removed: list[str]) -> dict[str, Any]:
    """One map for ``SET x += …``: a null value removes its property."""
    return {**_values(values), **dict.fromkeys(removed)}


class CypherConnector(GraphConnector):
    """A Bolt graph database, read with portable Cypher."""

    config: CypherConnectionSettings
    node_id = "elementId"  # the function that reads a node's own id; a vendor without elementId overrides it
    node_by_id = "elementId(n) = $id"  # finds a node by its id; a vendor without elementId overrides it
    edge_order = "elementId(r)"  # orders a node's edges for paging; a vendor without elementId overrides it

    def __init__(self, config: BaseModel) -> None:
        super().__init__(config)
        self._driver: AsyncDriver | None = None

    async def open(self) -> None:
        self._driver = AsyncGraphDatabase.driver(
            self.config.uri, auth=(self.config.username, self.config.password.get_secret_value())
        )

    async def close(self) -> None:
        if self._driver is not None:
            await self._driver.close()
            self._driver = None

    async def run(self, query: str, **parameters: Any) -> list[Any]:
        """Run a read query and return its records.

        A source that cannot be reached is ``SourceUnavailable``; one that answers
        with an error is ``SourceRefused``, carrying the source's own message.
        """
        return await self._execute(query, parameters, READ_ACCESS)

    async def write(self, query: str, **parameters: Any) -> list[Any]:
        """Run a schema or write query in its own auto-commit transaction, with the errors of ``run``."""
        return await self._execute(query, parameters, WRITE_ACCESS)

    async def _execute(self, query: str, parameters: dict[str, Any], mode: str) -> list[Any]:
        records, _ = await self._execute_with_summary(query, parameters, mode)
        return records

    async def _execute_with_summary(self, query: str, parameters: dict[str, Any], mode: str) -> tuple[list[Any], Any]:
        if self._driver is None:
            await self.open()
        assert self._driver is not None
        try:
            async with self._driver.session(database=self.config.database, default_access_mode=mode) as s:
                result = await s.run(query, parameters)
                records = [record async for record in result]
                return records, await result.consume()
        except Neo4jError as error:
            raise SourceRefused(f"{self.manifest.title} refused the request: {error.message or error}") from error
        except (ServiceUnavailable, SessionExpired, OSError) as error:
            raise SourceUnavailable(f"{self.manifest.title} did not answer: {error}") from error

    async def version(self) -> str | None:
        if self._driver is None:
            await self.open()
        assert self._driver is not None
        info = await self._driver.get_server_info()
        return info.agent

    async def label_counts(self) -> dict[str, int]:
        """Nodes per label. Portable, so it scans every node; vendors override it."""
        records = await self.run("MATCH (n) UNWIND labels(n) AS label RETURN label, count(*) AS count")
        return {r["label"]: r["count"] for r in records}

    async def type_counts(self) -> dict[str, int]:
        """Relationships per type. Portable, so it scans every relationship; vendors override it."""
        records = await self.run("MATCH ()-[r]->() RETURN type(r) AS type, count(*) AS count")
        return {r["type"]: r["count"] for r in records}

    async def _keys(self, pattern: str) -> list[str]:
        records = await self.run(
            f"MATCH {pattern} WITH x LIMIT $sample UNWIND keys(x) AS key RETURN DISTINCT key ORDER BY key",
            sample=PROPERTY_SAMPLE,
        )
        return [r["key"] for r in records]

    async def schema(self) -> GraphSchema:
        labels = await self.label_counts()
        types = await self.type_counts()
        return GraphSchema(
            node_labels=[
                LabelInfo(name=name, count=count, properties=await self._keys(f"(x:{quote(name)})"))
                for name, count in sorted(labels.items())
            ],
            relationship_types=[
                LabelInfo(name=name, count=count, properties=await self._keys(f"()-[x:{quote(name)}]->()"))
                for name, count in sorted(types.items())
            ],
        )

    async def sample(self, label: str, limit: int, scope: Scope | None = None) -> list[Node]:
        params: dict[str, Any] = {"limit": limit}
        clause = ""
        if scope is not None:
            rule = scope.node_rule(label)
            if rule is None:
                return []
            where = [*filters("n", rule.where, params), *members("n", scope, params, self.node_id)]
            clause = f" WHERE {' AND '.join(where)}" if where else ""
        records = await self.run(f"MATCH (n:{quote(label)}){clause} RETURN n LIMIT $limit", **params)
        return [to_node(r["n"]) for r in records]

    async def _found(self, node_id: str, scope: Scope | None, params: dict[str, Any]) -> str | None:
        """The ``MATCH`` of the node inside ``scope``, its params added; ``None`` when it is not there."""
        params["id"] = node_id
        inside = f" AND {self._inside('n', scope, params)}" if scope is not None else ""
        found = f"MATCH (n) WHERE {self.node_by_id}{inside}"
        return found if await self.run(f"{found} RETURN n LIMIT 1", **params) else None

    def _inside(self, var: str, scope: Scope, params: dict[str, Any], *, edge: bool = False) -> str:
        """The condition that keeps node or relationship ``var`` inside ``scope``."""
        return scope_condition(var, scope, params, node_id=self.node_id, edge=edge)

    def _other(self, scope: Scope | None, params: dict[str, Any]) -> str:
        """The condition on ``r`` and ``m`` that keeps both inside ``scope``."""
        if scope is None:
            return ""
        return f" WHERE {self._inside('r', scope, params, edge=True)} AND {self._inside('m', scope, params)}"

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
        params: dict[str, Any] = {}
        found = await self._found(node_id, scope, params)
        if found is None:
            return Subgraph(nodes=[], edges=[])
        left, right = {"out": ("-", "->"), "in": ("<-", "-"), "both": ("-", "-")}[direction]
        typed = f":{quote(via)}" if via else ""
        records = await self.run(
            f"{found} MATCH (n){left}[r{typed}]{right}(m){self._other(scope, params)} "
            f"RETURN n, r, m ORDER BY {self.edge_order} SKIP $skip LIMIT $limit",
            **params,
            skip=skip,
            limit=limit,
        )
        if not records:
            start = await self.run(f"{found} RETURN n", **params)
            return Subgraph(nodes=[to_node(start[0]["n"])], edges=[])
        nodes = {records[0]["n"].element_id: to_node(records[0]["n"])}
        for record in records:
            nodes.setdefault(record["m"].element_id, to_node(record["m"]))
        return Subgraph(nodes=list(nodes.values()), edges=[to_edge(r["r"]) for r in records])

    async def neighbour_counts(self, node_id: str, scope: Scope | None = None) -> list[EdgeCount] | None:
        params: dict[str, Any] = {}
        found = await self._found(node_id, scope, params)
        if found is None:
            return None
        other = self._other(scope, params)
        counts: list[EdgeCount] = []
        for direction, pattern in (("out", "(n)-[r]->(m)"), ("in", "(n)<-[r]-(m)")):
            records = await self.run(
                f"{found} MATCH {pattern}{other} "
                "UNWIND labels(m) AS other RETURN type(r) AS type, other, count(*) AS count ORDER BY type, other",
                **params,
            )
            counts += [EdgeCount(type=r["type"], direction=direction, other=r["other"], count=r["count"])
                       for r in records]  # fmt: skip
        return counts

    async def neighbourhood_ids(self, neighbourhood: Neighbourhood, scope: Scope, cap: int) -> list[Any]:
        params: dict[str, Any] = {}
        seed = neighbourhood.seed
        held = filters("s", seed.where, params)
        left, right = {"out": ("-", "->"), "in": ("<-", "-"), "both": ("-", "-")}[neighbourhood.direction]
        types = "|".join(quote(t) for t in neighbourhood.via)
        records = await self.run(  # a path's nodes include its seed, so the Scope holds for the seed too
            f"MATCH (s:{quote(seed.name)}){' WHERE ' + ' AND '.join(held) if held else ''} "
            f"MATCH p = (s){left}[:{types}*0..{neighbourhood.hops}]{right}(m) "
            f"WHERE all(x IN nodes(p) WHERE {self._inside('x', scope, params)}) "
            f"AND all(r IN relationships(p) WHERE {self._inside('r', scope, params, edge=True)}) "
            f"RETURN DISTINCT {self.node_id}(m) AS id LIMIT {bind(params, cap + 1)}",
            **params,
        )
        return [r["id"] for r in records]

    async def profile(self, label: str, keys: tuple[str, ...]) -> list[ValueProfile]:
        records = await self.run(
            f"MATCH (n:{quote(label)}) WITH n LIMIT $limit RETURN [k IN $keys | n[k]] AS v",
            limit=PROFILE_SAMPLE,
            keys=list(keys),
        )
        return summarise(keys, [dict(zip(keys, r["v"], strict=True)) for r in records])

    async def joins(self, types: list[str]) -> list[Join]:
        found: list[Join] = []
        for name in types:
            records = await self.run(
                f"MATCH (a)-[:{quote(name)}]->(b) WITH a, b LIMIT $limit "
                "UNWIND labels(a) AS s UNWIND labels(b) AS t RETURN DISTINCT s, t",
                limit=PROFILE_SAMPLE,
            )
            found += [Join(type=name, source=r["s"], target=r["t"]) for r in records]
        return found

    async def distinct_values(self, label: str, key: str) -> list[Any]:
        value = f"n.{quote(key)}"
        records = await self.run(
            f"MATCH (n:{quote(label)}) WHERE {value} IS NOT NULL RETURN DISTINCT {value} AS v LIMIT $limit",
            limit=PROFILE_SAMPLE,
        )
        return [plain(r["v"]) for r in records]

    async def duplicates(self, label: str, keys: tuple[str, ...]) -> Duplicates:
        held = " AND ".join(f"n.{quote(k)} IS NOT NULL" for k in keys)
        values = ", ".join(f"n.{quote(k)}" for k in keys)
        records = await self.run(
            f"MATCH (n:{quote(label)}) WHERE {held} WITH [{values}] AS v, count(*) AS c WHERE c > 1 "
            "RETURN count(v) AS values, coalesce(sum(c), 0) AS nodes"
        )
        return Duplicates(values=records[0]["values"], nodes=records[0]["nodes"])

    async def violations(self, label: str, key: str, rule: ValueRule) -> int:
        value = f"n.{quote(key)}"
        where = {
            "missing": f"{value} IS NULL",
            "below": f"{value} < $bound",
            "above": f"{value} > $bound",
            "outside": f"{value} IS NOT NULL AND NOT {value} IN $values",
        }[rule.kind]
        records = await self.run(
            f"MATCH (n:{quote(label)}) WHERE {where} RETURN count(n) AS c", bound=rule.bound, values=rule.values
        )
        return records[0]["c"]

    # ── records: by their key, in batches of one UNWIND each ──

    def _records(
        self,
        label: str,
        key: str,
        where: dict[str, Any] | None,
        scope: Scope | None,
        params: dict[str, Any],
        search: Search | None = None,
    ) -> str | None:
        """``MATCH … WHERE …`` for the ``label`` nodes holding ``key``; ``None`` when ``scope`` leaves the label out."""
        conditions = [f"n.{quote(key)} IS NOT NULL"]
        conditions += [f"n.{quote(prop)} = {bind(params, value)}" for prop, value in (where or {}).items()]
        if search is not None and search.keys:
            text = bind(params, search.text)
            conditions.append("(" + " OR ".join(f"n.{quote(k)} CONTAINS {text}" for k in search.keys) + ")")
        if scope is not None:
            rule = scope.node_rule(label)
            if rule is None:
                return None
            conditions += [*filters("n", rule.where, params), *members("n", scope, params, self.node_id)]
        return f"MATCH (n:{quote(label)}) WHERE {' AND '.join(conditions)}"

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
        params: dict[str, Any] = {}
        match = self._records(label, key, where, scope, params, search)
        if match is None:
            return []
        value, order = f"n.{quote(key)}", "ASC"
        if after is not None:
            match += f" AND {value} > {bind(params, after)}"
        elif before is not None:
            match += f" AND {value} < {bind(params, before)}"
            order = "DESC"
        records = await self.run(f"{match} RETURN n ORDER BY {value} {order} LIMIT {bind(params, limit)}", **params)
        nodes = [to_node(r["n"]) for r in records]
        return nodes[::-1] if order == "DESC" else nodes

    async def count_records(
        self,
        label: str,
        key: str,
        where: dict[str, Any] | None = None,
        *,
        scope: Scope | None = None,
        search: Search | None = None,
    ) -> int:
        params: dict[str, Any] = {}
        match = self._records(label, key, where, scope, params, search)
        if match is None:
            return 0
        records = await self.run(f"{match} RETURN count(n) AS c", **params)
        return records[0]["c"]

    async def count_edge_type(self, type_: str, source: str, target: str, *, scope: Scope | None = None) -> int:
        params: dict[str, Any] = {}
        where = ""
        if scope is not None:
            inside = [
                self._inside("a", scope, params),
                self._inside("b", scope, params),
                self._inside("e", scope, params, edge=True),
            ]
            where = " WHERE " + " AND ".join(f"({c})" for c in inside)
        records = await self.run(
            f"MATCH (a:{quote(source)})-[e:{quote(type_)}]->(b:{quote(target)}){where} RETURN count(e) AS c", **params
        )
        return records[0]["c"]

    async def count_anchor_matches(
        self, from_label: str, from_key: str, to_label: str, to_key: str, *, case_insensitive: bool = False
    ) -> int:
        def compared(value: str) -> str:  # text lower-cased, other values as they are; valueType reads on both
            if not case_insensitive:
                return value
            return f"CASE WHEN valueType({value}) STARTS WITH 'STRING' THEN toLower({value}) ELSE {value} END"

        theirs, ours = f"b.{quote(to_key)}", f"a.{quote(from_key)}"
        records = await self.run(
            f"MATCH (b:{quote(to_label)}) WHERE {theirs} IS NOT NULL WITH collect(DISTINCT {compared(theirs)}) AS vs "
            f"MATCH (a:{quote(from_label)}) WHERE {ours} IS NOT NULL AND {compared(ours)} IN vs RETURN count(a) AS c"
        )
        return records[0]["c"]

    async def values_by_keys(self, label: str, key: str, values: list[Any]) -> dict[Any, dict[str, Any]]:
        if not values:
            return {}
        records = await self.run(f"MATCH (n:{quote(label)}) WHERE n.{quote(key)} IN $values RETURN n", values=values)
        nodes = [to_node(r["n"]) for r in records]
        return {n.properties[key]: n.properties for n in nodes}

    async def edges_by_ends(
        self, type_: str, source: End, target: End, pairs: list[tuple[Any, Any]]
    ) -> dict[tuple[Any, Any], list[dict[str, Any]]]:
        if not pairs:
            return {}
        records = await self.run(
            f"UNWIND $rows AS r MATCH {self._ends(type_, source, target)} RETURN r.source AS s, r.target AS t, e",
            rows=[{"source": s, "target": t} for s, t in dict.fromkeys(pairs)],
        )
        found: dict[tuple[Any, Any], list[dict[str, Any]]] = {}
        for r in records:
            found.setdefault((r["s"], r["t"]), []).append(plain(dict(r["e"])))
        return found

    async def edges_on(
        self, type_: str, source: End, target: End, values: list[Any], side: Literal["source", "target"]
    ) -> list[EdgeRow]:
        if not values:
            return []
        on, key = ("a", source.key) if side == "source" else ("b", target.key)
        records = await self.run(
            f"MATCH (a:{quote(source.label)})-[e:{quote(type_)}]->(b:{quote(target.label)}) "
            f"WHERE {on}.{quote(key)} IN $values "
            f"RETURN a.{quote(source.key)} AS s, b.{quote(target.key)} AS t, e ORDER BY s, t",
            values=values,
        )
        return [EdgeRow(source=r["s"], target=r["t"], values=plain(dict(r["e"]))) for r in records]

    async def count_edges(self, label: str, key: str, values: list[Any]) -> int:
        if not values:
            return 0
        records = await self.run(
            f"MATCH (n:{quote(label)}) WHERE n.{quote(key)} IN $values MATCH (n)-[r]-() RETURN count(DISTINCT r) AS c",
            values=values,
        )
        return records[0]["c"]

    async def edge_counts(self, label: str, key: str, value: Any) -> list[EdgeCount]:
        found: list[EdgeCount] = []
        for direction, pattern in (("out", "(n)-[r]->(m)"), ("in", "(n)<-[r]-(m)")):
            records = await self.run(
                f"MATCH (n:{quote(label)}) WHERE n.{quote(key)} = $value MATCH {pattern} "
                "UNWIND labels(m) AS other RETURN type(r) AS type, other, count(*) AS count ORDER BY type, other",
                value=value,
            )
            found += [
                EdgeCount(type=r["type"], direction=direction, other=r["other"], count=r["count"]) for r in records
            ]
        return found

    async def create_nodes(self, label: str, rows: list[dict[str, Any]]) -> int:
        if not rows:
            return 0
        records = await self.write(
            f"UNWIND $rows AS r CREATE (n:{quote(label)}) SET n = r RETURN count(n) AS c",
            rows=[_values(row) for row in rows],
        )
        return records[0]["c"]

    def _ends(self, type_: str, source: End, target: End) -> str:
        """The pattern of a ``type_`` edge from the node ``r.source`` names to the node ``r.target`` names."""
        return (
            f"(a:{quote(source.label)} {{{quote(source.key)}: r.source}})-[e:{quote(type_)}]->"
            f"(b:{quote(target.label)} {{{quote(target.key)}: r.target}})"
        )

    _NAMED = "WHERE r.load IS NULL OR (e._inv_load_id = r.load AND e._inv_row = r.row)"  # ``EdgeRow.stamped``

    async def _per_row(
        self, query: str, rows: list[EdgeRow], values: Callable[[EdgeRow], dict[str, Any]]
    ) -> list[EdgeRow]:
        """Run ``query`` over the rows, each numbered ``r.i`` with its ends and ``values``; the rows not returned."""
        if not rows:
            return []
        params = [{"i": i, **_row(row), **values(row)} for i, row in enumerate(rows)]
        done = {r["i"] for r in await self.write(query, rows=params)}
        return [row for i, row in enumerate(rows) if i not in done]

    async def create_edges(self, type_: str, source: End, target: End, rows: list[EdgeRow]) -> list[EdgeRow]:
        query = (
            f"UNWIND $rows AS r MATCH (a:{quote(source.label)} {{{quote(source.key)}: r.source}}) "
            f"MATCH (b:{quote(target.label)} {{{quote(target.key)}: r.target}}) "
            f"CREATE (a)-[e:{quote(type_)}]->(b) SET e = r.values RETURN DISTINCT r.i AS i"
        )
        return await self._per_row(query, rows, lambda row: {"values": _values(row.values)})

    async def update_nodes(self, label: str, key: str, rows: list[NodeUpdate]) -> list[Any]:
        if not rows:
            return []
        params = [{"key": row.key, "set": _changes(row.set, row.unset)} for row in rows]
        records = await self.write(
            f"UNWIND $rows AS r MATCH (n:{quote(label)}) WHERE n.{quote(key)} = r.key SET n += r.set "
            "RETURN DISTINCT r.key AS key",
            rows=params,
        )
        found = {r["key"] for r in records}
        return [row.key for row in rows if row.key not in found]

    async def update_edges(self, type_: str, source: End, target: End, rows: list[EdgeRow]) -> list[EdgeRow]:
        match = f"MATCH {self._ends(type_, source, target)} {self._NAMED}"
        query = f"UNWIND $rows AS r {match} SET e += r.set RETURN DISTINCT r.i AS i"
        return await self._per_row(query, rows, lambda row: {"set": _changes(row.set, row.unset)})

    async def delete_nodes(self, label: str, key: str, values: list[Any]) -> Deleted:
        if not values:
            return Deleted(nodes=0, edges=0)
        match = f"MATCH (n:{quote(label)}) WHERE n.{quote(key)} IN $values"
        counted = await self.run(
            f"{match} OPTIONAL MATCH (n)-[r]-() RETURN count(DISTINCT n) AS n, count(DISTINCT r) AS r", values=values
        )
        await self.write(f"{match} DETACH DELETE n", values=values)
        return Deleted(nodes=counted[0]["n"], edges=counted[0]["r"])

    async def delete_edges(self, type_: str, source: End, target: End, rows: list[EdgeRow]) -> Deleted:
        if not rows:
            return Deleted(nodes=0, edges=0)
        params = [_row(row) for row in rows]
        records = await self.write(
            f"UNWIND $rows AS r MATCH {self._ends(type_, source, target)} {self._NAMED} DELETE e RETURN count(*) AS c",
            rows=params,
        )
        return Deleted(nodes=0, edges=records[0]["c"])

    # ── indexes: Neo4j's syntax, read only; a vendor with another one overrides this ──

    async def indexes(self) -> list[IndexInfo]:
        found = [
            IndexInfo(
                label=r["labelsOrTypes"][0],
                keys=tuple(r["properties"]),
                kind=INDEX_TYPES[r["type"]],
                name=r["name"],
            )
            for r in await self.run("SHOW INDEXES")
            if r["entityType"] == "NODE" and r["type"] in INDEX_TYPES and r["owningConstraint"] is None
        ]
        found += [
            IndexInfo(label=r["labelsOrTypes"][0], keys=tuple(r["properties"]), kind=IndexKind.UNIQUE, name=r["name"])
            for r in await self.run("SHOW CONSTRAINTS")
            if r["entityType"] == "NODE" and "UNIQUENESS" in r["type"] and "KEY" not in r["type"]
        ]
        return sorted(found, key=lambda i: (i.label, i.keys, i.kind))

    async def run_compiled(self, compiled: CompiledQuery) -> Subgraph:
        nodes: dict[str, Node] = {}
        edges: dict[str, Edge] = {}
        for record in await self.run(compiled.text, **compiled.params):
            for value in record.values():
                if isinstance(value, Neo4jNode):
                    nodes.setdefault(value.element_id, to_node(value))
                elif isinstance(value, Relationship):
                    edges.setdefault(value.element_id, to_edge(value))
        return Subgraph(nodes=list(nodes.values()), edges=list(edges.values()))

    async def run_aggregate_compiled(self, compiled: CompiledQuery) -> list[dict[str, Any]]:
        aggregate = compiled.aggregate
        assert aggregate is not None
        rows = []
        for record in await self.run(compiled.text, **compiled.params):
            row: dict[str, Any] = {"group": record["g"] if aggregate.group is not None else None}
            for i, m in enumerate(aggregate.measures):
                row[m.name] = record[f"m{i}"]
                if m.fn in ("sum", "avg"):
                    row[f"{m.name}#n"] = record[f"m{i}n"]
            rows.append(row)
        return rows

    async def explain(self, compiled: CompiledQuery) -> ExplainPlan:
        """Neo4j's ``PROFILE`` tree, root first; a vendor whose plan comes back as rows overrides it."""
        _, summary = await self._execute_with_summary("PROFILE " + compiled.text, compiled.params, READ_ACCESS)
        steps: list[ExplainStep] = []

        def walk(operator: dict[str, Any]) -> None:
            args = operator.get("args", {})
            name = str(operator.get("operatorType", "?")).split("@")[0]
            steps.append(
                ExplainStep(
                    operator=name,
                    estimated_rows=args.get("EstimatedRows"),
                    actual_rows=operator.get("rows"),
                    index=args.get("Details") if "Index" in name else None,
                )
            )
            for child in operator.get("children", []):
                walk(child)

        if summary.profile:
            walk(summary.profile)
        filtered = any(n.where for n in [compiled.match.start, *(h.node for h in compiled.match.hops)])
        return ExplainPlan(steps=steps, warnings=scan_warnings(steps, filtered))
