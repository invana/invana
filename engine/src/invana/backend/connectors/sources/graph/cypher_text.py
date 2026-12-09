"""Cypher text for filters and Scopes, shared by the Cypher connector and the QueryPlan compiler.

Names are quoted and every value becomes a ``$param`` in the caller's ``params``;
no driver is imported, so the compiler can use it anywhere. A condition is a
leaf or an ``all`` / ``any`` group of conditions, written with parentheses::

    params = {}
    where = scope_condition("n", scope, params, node_id="elementId")   # "((n:`airport` AND n.`opened` >= $p0) OR ...)"

``node_id`` is the function that reads a node's own id, which a neighbourhood's
members are compared with: ``elementId`` on Neo4j, ``id`` on Memgraph.
"""

from typing import Any

from invana.backend.connectors.sources.graph.base import MatchAll, MatchAny, MatchCondition, MatchFilter, Scope

OPS = {"eq": "=", "ne": "<>", "lt": "<", "lte": "<=", "gt": ">", "gte": ">=", "in": "IN", "contains": "CONTAINS"}


def quote(name: str) -> str:
    """Quote a label, type or key for Cypher."""
    return "`" + name.replace("`", "``") + "`"


def bind(params: dict[str, Any], value: Any) -> str:
    """Add ``value`` to ``params`` and return its placeholder."""
    name = f"p{len(params)}"
    params[name] = value
    return f"${name}"


def _leaf(var: str, f: MatchFilter, params: dict[str, Any]) -> str:
    """``f`` on ``var``: true when any of its values satisfies the op, or the key is absent and that may pass."""
    key = f"{var}.{quote(f.key)}"
    stored = f"toString({key})" if f.text else key
    parts = []
    for value in [f.value] if f.text else f.values:
        if f.op == "outside":
            low, high = value
            parts.append(f"{key} <= {bind(params, low)} OR {key} >= {bind(params, high)}")
        else:
            parts.append(f"{stored} {OPS[f.op]} {bind(params, value)}")
    if f.or_missing:
        parts.append(f"{key} IS NULL")
    return parts[0] if len(parts) == 1 and f.op != "outside" else "(" + " OR ".join(parts) + ")"


def condition(var: str, c: MatchCondition, params: dict[str, Any]) -> str:
    """``c`` on ``var``: a leaf, or a group with its conditions in parentheses."""
    if isinstance(c, MatchAll):
        return "(" + " AND ".join(condition(var, one, params) for one in c.all) + ")"
    if isinstance(c, MatchAny):
        return "(" + " OR ".join(condition(var, one, params) for one in c.any) + ")"
    return _leaf(var, c, params)


def filters(var: str, where: list[MatchCondition], params: dict[str, Any]) -> list[str]:
    """One condition per entry, to be joined with AND."""
    return [condition(var, c, params) for c in where]


def members(var: str, scope: Scope, params: dict[str, Any], node_id: str) -> list[str]:
    """The condition that keeps node ``var`` among ``scope``'s neighbourhood; none when it has no neighbourhood.

    The ids are one ``$members`` param, however many nodes a query keeps among them.
    """
    if scope.members is None:
        return []
    params["members"] = scope.members
    return [f"{node_id}({var}) IN $members"]


def scope_condition(var: str, scope: Scope, params: dict[str, Any], *, node_id: str, edge: bool = False) -> str:
    """True when one of ``scope``'s rules names ``var`` (its label, or its relationship type) and its conditions hold,
    and a node is among the neighbourhood's members."""
    rules = scope.edges if edge else scope.nodes
    if not rules:
        return "false"
    options = []
    for rule in rules:
        named = f"type({var}) = {bind(params, rule.name)}" if edge else f"{var}:{quote(rule.name)}"
        options.append(" AND ".join([named, *filters(var, rule.where, params)]))
    either = "(" + " OR ".join(f"({o})" for o in options) + ")"
    return either if edge else " AND ".join([*members(var, scope, params, node_id), either])
