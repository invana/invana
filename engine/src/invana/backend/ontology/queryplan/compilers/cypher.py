"""The Cypher compiler: labels, types and keys quoted, every value a ``$param``.

One ``MATCH`` per hop, so a later hop starts from the node the one before it
reached; an anchor is a ``MATCH`` on the next label joined by its key pair. The
World's Scope adds its filters to every node and relationship on the path::

    MATCH (n0:`airport`) WHERE n0.`code` = $p0 AND n0.`opened` >= $p1
    MATCH (n0)-[r1:`route`]->(n1:`airport`) WHERE n1.`opened` >= $p2
    RETURN n0, r1, n1 LIMIT $limit
"""

from typing import Any

from invana.backend.connectors.sources.graph.base import CompiledQuery, Match, MatchFilter, MatchNode, Scope
from invana.backend.connectors.sources.graph.cypher_text import filters, quote

ARROWS = {"out": ("-", "->"), "in": ("<-", "-"), "both": ("-", "-")}


def _scoped(scope: Scope | None, name: str, *, edge: bool) -> list[MatchFilter] | None:
    """The Scope's filters for a label or type; None when the Scope leaves it out entirely."""
    if scope is None:
        return []
    rule = scope.edge_rule(name) if edge else scope.node_rule(name)
    return None if rule is None else rule.where


def compile_match(match: Match) -> CompiledQuery:
    """Cypher for ``match``, with its values in ``params``."""
    params: dict[str, Any] = {}

    def where(var: str, node: MatchNode, extra: list[str]) -> str:
        scoped = _scoped(match.scope, node.label, edge=False)
        conditions = [*extra, *filters(var, node.where, params)]
        conditions += ["false"] if scoped is None else filters(var, scoped, params)
        return f" WHERE {' AND '.join(conditions)}" if conditions else ""

    lines = [f"MATCH (n0:{quote(match.start.label)}){where('n0', match.start, [])}"]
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
        scoped = _scoped(match.scope, hop.type, edge=True)
        edge = ["false"] if scoped is None else filters(f"r{i}", scoped, params)
        lines.append(f"MATCH (n{i - 1}){left}[r{i}:{quote(hop.type)}]{right}{node}{where(f'n{i}', hop.node, edge)}")
        returned += [f"r{i}", f"n{i}"]
    params["limit"] = match.limit
    lines.append(f"RETURN {', '.join(returned)} LIMIT $limit")
    return CompiledQuery(protocol="cypher", text="\n".join(lines), params=params, match=match)
