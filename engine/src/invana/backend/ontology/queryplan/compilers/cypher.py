"""The Cypher compiler: labels, types and keys quoted, every value a ``$param``, one condition per line.

One ``MATCH`` per hop, so a later hop starts from the node the one before it
reached; an anchor is a ``MATCH`` on the next label joined by its key pair. The
World's Scope adds its filters to every node and relationship on the path, each
on a line of its own, so ``world_lines`` can name them::

    MATCH (n0:`airport`)
    WHERE n0.`code` = $p0
      AND n0.`opened` >= $p1                 ← the World's
    MATCH (n0)-[r1:`route`]->(n1:`airport`)
    WHERE n1.`opened` >= $p2                 ← the World's
    RETURN n0, r1, n1 LIMIT $limit

A step's ``edge_where`` filters the relationship it crosses, on the step's own
line. A World with a neighbourhood keeps every node among its members
(``elementId(n1) IN $members``, the World's), compared by ``node_id``.

A type with subtypes reads each of its labels with that label's Scope filters.
At the start of a plan that is one ``MATCH`` per label under ``UNION``, so each
uses its label's index (Memgraph scans every node for a label disjunction); a
later hop, which expands from the node before it, filters on the labels::

    CALL {
      MATCH (n0:`Airline`)
      RETURN n0
      UNION
      MATCH (n0:`Publisher`)
      RETURN n0
    }
    MATCH (n0)-[r1:`hubAt`]->(n1)
    WHERE ((n1:`Airport`) OR (n1:`Heliport`))
"""

from typing import Any

from invana.backend.connectors.sources.graph.base import (
    CompiledQuery,
    Match,
    MatchAggregate,
    MatchCondition,
    MatchHop,
    MatchMeasure,
    MatchNode,
    Scope,
)
from invana.backend.connectors.sources.graph.cypher_text import filters, members, quote

ARROWS = {"out": ("-", "->"), "in": ("<-", "-"), "both": ("-", "-")}


def _scoped(scope: Scope | None, name: str, *, edge: bool) -> list[MatchCondition] | None:
    """The Scope's filters for a label or type; None when the Scope leaves it out entirely."""
    if scope is None:
        return []
    rule = scope.edge_rule(name) if edge else scope.node_rule(name)
    return None if rule is None else rule.where


class _Writer:
    """The lines of one query, each marked when the World's Scope added it, and its params."""

    def __init__(self, scope: Scope | None, node_id: str) -> None:
        self.scope = scope
        self.node_id = node_id
        self.params: dict[str, Any] = {}
        self.world: list[str] = []
        self.lines: list[tuple[str, bool]] = []

    def scoped(self, var: str, where: list[MatchCondition], *, node: bool = True) -> list[str]:
        """The World's conditions on ``var``: its rule's, and for a node the neighbourhood's members."""
        before = set(self.params)
        found = filters(var, where, self.params)
        if node and self.scope is not None:
            found += members(var, self.scope, self.params, self.node_id)
        self.world.extend(k for k in self.params if k not in before)
        return found

    def clause(self, head: str, conditions: list[tuple[str, bool]], indent: str = "") -> None:
        self.lines.append((indent + head, False))
        for i, (condition, added) in enumerate(conditions):
            self.lines.append((f"{indent}{'WHERE' if i == 0 else '  AND'} {condition}", added))

    def on_node(self, var: str, node: MatchNode) -> list[tuple[str, bool]]:
        found = [(c, False) for c in filters(var, node.where, self.params)]
        if len(node.labels) == 1:
            rule = _scoped(self.scope, node.labels[0], edge=False)
            return found + ([("false", True)] if rule is None else [(c, True) for c in self.scoped(var, rule)])
        each, added = [], False
        for label in node.labels:
            rule = _scoped(self.scope, label, edge=False)
            if rule is not None:
                conditions = self.scoped(var, rule)
                added = added or bool(conditions)
                each.append(" AND ".join([f"{var}:{quote(label)}", *conditions]))
        return [*found, (f"({' OR '.join(f'({c})' for c in each)})", added) if each else ("false", True)]

    def start(self, node: MatchNode) -> None:
        if len(node.labels) == 1:
            self.clause(f"MATCH {_pattern('n0', node)}", self.on_node("n0", node))
            return
        branches = [label for label in node.labels if _scoped(self.scope, label, edge=False) is not None]
        if not branches:
            self.clause("MATCH (n0)", [("false", True)])
            return
        self.lines.append(("CALL {", False))
        for i, label in enumerate(branches):
            if i:
                self.lines.append(("  UNION", False))
            rule = _scoped(self.scope, label, edge=False) or []
            own = [(c, False) for c in filters("n0", node.where, self.params)]
            self.clause(f"MATCH (n0:{quote(label)})", own + [(c, True) for c in self.scoped("n0", rule)], indent="  ")
            self.lines.append(("  RETURN n0", False))
        self.lines.append(("}", False))

    def hop(self, i: int, hop: MatchHop) -> list[str]:
        """Write hop ``i``; the variables it returns."""
        node = _pattern(f"n{i}", hop.node)
        if hop.anchor is not None:
            before, this = (f"n{i - 1}.{quote(hop.anchor[0])}", f"n{i}.{quote(hop.anchor[1])}")
            join = f"toLower({this}) = toLower({before})" if hop.fold else f"{this} = {before}"
            self.clause(f"MATCH {node}", [(join, False), *self.on_node(f"n{i}", hop.node)])
            return [f"n{i}"]
        left, right = ARROWS[hop.direction]
        assert hop.type is not None
        rule = _scoped(self.scope, hop.type, edge=True)
        own = [(c, False) for c in filters(f"r{i}", hop.edge_where, self.params)]
        edge = [("false", True)] if rule is None else [(c, True) for c in self.scoped(f"r{i}", rule, node=False)]
        head = f"MATCH (n{i - 1}){left}[r{i}:{quote(hop.type)}]{right}{node}"
        self.clause(head, [*own, *edge, *self.on_node(f"n{i}", hop.node)])
        return [f"r{i}", f"n{i}"]


def _pattern(var: str, node: MatchNode) -> str:
    return f"({var}:{quote(node.labels[0])})" if len(node.labels) == 1 else f"({var})"


def _matched(match: Match, node_id: str) -> tuple[_Writer, list[str]]:
    """The writer holding the ``MATCH`` lines of ``match``, and the variables they bind."""
    w = _Writer(match.scope, node_id)
    w.start(match.start)
    returned = ["n0"]
    for i, hop in enumerate(match.hops, 1):
        returned += w.hop(i, hop)
    return w, returned


def _compiled(w: _Writer, match: Match, aggregate: MatchAggregate | None = None) -> CompiledQuery:
    return CompiledQuery(
        protocol="cypher",
        text="\n".join(text for text, _ in w.lines),
        params=w.params,
        match=match,
        aggregate=aggregate,
        world_lines=[i for i, (_, added) in enumerate(w.lines, 1) if added],
        world_params=w.world,
    )


def compile_match(match: Match, node_id: str) -> CompiledQuery:
    """Cypher for ``match``, with its values in ``params`` and the World's lines and params named; ``node_id`` is
    the database's function for a node's own id."""
    w, returned = _matched(match, node_id)
    w.params["limit"] = match.limit
    w.lines.append((f"RETURN {', '.join(returned)} LIMIT $limit", False))
    return _compiled(w, match)


def _measure(i: int, m: MatchMeasure) -> list[str]:
    """The columns of measure ``i``: its value, and for ``sum`` and ``avg`` the values counted (Memgraph refuses an
    aggregation inside ``CASE``, so a sum of nothing is made null by the engine)."""
    column = f"m{i}"
    if m.fn == "count":
        return [f"count(*) AS {column}"]
    value = f"n{m.at}.{quote(m.key or '')}"
    if m.fn in ("sum", "avg"):
        return [f"sum({value}) AS {column}", f"count({value}) AS {column}n"]
    return [f"{m.fn}({value}) AS {column}"]


def compile_aggregate(match: Match, aggregate: MatchAggregate, node_id: str) -> CompiledQuery:
    """Cypher for an aggregate over ``match``: a row per group, ``g`` and ``m0``, ``m1``, … per measure.

    A path with no group value is left out. A date grouped into buckets is grouped by its day, which
    the engine rolls up. Every group is returned; the engine orders them and cuts the limit.
    """
    w, bound = _matched(match, node_id)
    group = aggregate.group
    if group is not None:
        key = f"n{group.at}.{quote(group.key)}"
        expr = f"substring(toString({key}), 0, 10)" if group.day else key
        w.lines.append((f"WITH {', '.join(bound)}, {expr} AS g WHERE g IS NOT NULL", False))
    columns = [column for i, m in enumerate(aggregate.measures) for column in _measure(i, m)]
    w.lines.append((f"RETURN {', '.join([*(['g'] if group else []), *columns])}", False))
    return _compiled(w, match, aggregate)
