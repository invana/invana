"""Cypher text for filters and Scopes, shared by the Cypher connector and the QueryPlan compiler.

Names are quoted and every value becomes a ``$param`` in the caller's ``params``;
no driver is imported, so the compiler can use it anywhere::

    params = {}
    where = scope_condition("n", scope.nodes, params)   # "((n:`airport` AND n.`opened` >= $p0) OR ...)"
"""

from typing import Any

from invana.backend.connectors.sources.graph.base import MatchFilter, ScopeRule

OPS = {"eq": "=", "ne": "<>", "lt": "<", "lte": "<=", "gt": ">", "gte": ">=", "in": "IN", "contains": "CONTAINS"}


def quote(name: str) -> str:
    """Quote a label, type or key for Cypher."""
    return "`" + name.replace("`", "``") + "`"


def bind(params: dict[str, Any], value: Any) -> str:
    """Add ``value`` to ``params`` and return its placeholder."""
    name = f"p{len(params)}"
    params[name] = value
    return f"${name}"


def condition(var: str, f: MatchFilter, params: dict[str, Any]) -> str:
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


def filters(var: str, where: list[MatchFilter], params: dict[str, Any]) -> list[str]:
    """One condition per filter, to be joined with AND."""
    return [condition(var, f, params) for f in where]


def scope_condition(var: str, rules: list[ScopeRule], params: dict[str, Any], *, edge: bool = False) -> str:
    """True when one rule names ``var`` (its label, or its relationship type) and its filters hold."""
    if not rules:
        return "false"
    options = []
    for rule in rules:
        named = f"type({var}) = {bind(params, rule.name)}" if edge else f"{var}:{quote(rule.name)}"
        options.append(" AND ".join([named, *filters(var, rule.where, params)]))
    return "(" + " OR ".join(f"({o})" for o in options) + ")"
