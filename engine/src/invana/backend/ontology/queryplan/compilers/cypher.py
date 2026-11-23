"""The Cypher compiler: labels, types and keys quoted, every value a ``$param``.

One ``MATCH`` per hop, so a later hop starts from the node the one before it
reached; an anchor is a ``MATCH`` on the next label joined by its key pair::

    MATCH (n0:`airport`) WHERE n0.`code` = $p0
    MATCH (n0)-[r1:`route`]->(n1:`airport`)
    RETURN n0, r1, n1 LIMIT $limit
"""

from typing import Any

from invana.backend.connectors.sources.graph.base import CompiledQuery, Match, MatchFilter, MatchNode

OPS = {"eq": "=", "ne": "<>", "lt": "<", "lte": "<=", "gt": ">", "gte": ">=", "in": "IN", "contains": "CONTAINS"}
ARROWS = {"out": ("-", "->"), "in": ("<-", "-"), "both": ("-", "-")}


def quote(name: str) -> str:
    """Quote a label, type or key for Cypher."""
    return "`" + name.replace("`", "``") + "`"


def compile_match(match: Match) -> CompiledQuery:
    """Cypher for ``match``, with its values in ``params``."""
    params: dict[str, Any] = {}

    def where(var: str, node: MatchNode, extra: list[str] | None = None) -> str:
        conditions = list(extra or [])
        for f in node.where:
            conditions.append(_condition(var, f, params))
        return f" WHERE {' AND '.join(conditions)}" if conditions else ""

    lines = [f"MATCH (n0:{quote(match.start.label)}){where('n0', match.start)}"]
    returned = ["n0"]
    for i, hop in enumerate(match.hops, 1):
        node = f"(n{i}:{quote(hop.node.label)})"
        if hop.anchor is not None:
            before, this = (f"n{i - 1}.{quote(hop.anchor[0])}", f"n{i}.{quote(hop.anchor[1])}")
            join = f"toLower({this}) = toLower({before})" if hop.fold else f"{this} = {before}"
            lines.append(f"MATCH {node}{where(f'n{i}', hop.node, [join])}")
            returned.append(f"n{i}")
            continue
        left, right = ARROWS[hop.direction]
        assert hop.type is not None
        lines.append(f"MATCH (n{i - 1}){left}[r{i}:{quote(hop.type)}]{right}{node}{where(f'n{i}', hop.node)}")
        returned += [f"r{i}", f"n{i}"]
    params["limit"] = match.limit
    lines.append(f"RETURN {', '.join(returned)} LIMIT $limit")
    return CompiledQuery(protocol="cypher", text="\n".join(lines), params=params, match=match)


def _condition(var: str, f: MatchFilter, params: dict[str, Any]) -> str:
    name = f"p{len(params)}"
    params[name] = f.value
    return f"{var}.{quote(f.key)} {OPS[f.op]} ${name}"
