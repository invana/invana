"""The Gremlin compiler: the plan rendered as the traversal a Gremlin connector builds.

The connector builds the traversal itself from the resolved ``Match``
(``traverse`` in the Gremlin connector), so no query text reaches the server;
this renders the same steps for people, values as ``$params``. When the World's
Scope filters a label or type the plan reads, a first line renders the
``SubgraphStrategy`` the connector applies, for those labels and types::

    g.withStrategies(SubgraphStrategy(vertices: __.or(__.hasLabel('airport').has('opened', gte($p0)))))
      .V().hasLabel('airport').has('code', eq($p1)).as('n0')
      .outE('route').as('r1').inV().hasLabel('airport').as('n1')
      .limit(25)
"""

import json
from typing import Any

from invana.backend.connectors.sources.graph.base import CompiledQuery, Match, MatchFilter, MatchNode, ScopeRule

OPS = {
    "eq": "eq",
    "ne": "neq",
    "lt": "lt",
    "lte": "lte",
    "gt": "gt",
    "gte": "gte",
    "in": "within",
    "contains": "containing",
    "outside": "outside",
}
STEPS = {"out": ("outE", "inV"), "in": ("inE", "outV"), "both": ("bothE", "otherV")}


def _s(name: str) -> str:
    return json.dumps(name).replace('"', "'")


def _has(where: list[MatchFilter], params: dict[str, Any]) -> str:
    text = ""
    for f in where:
        name = f"p{len(params)}"
        params[name] = f.value
        has = f".has({_s(f.key)}, {OPS[f.op]}(${name}))"
        text += f".or(__{has}, __.hasNot({_s(f.key)}))" if f.or_missing else has
    return text


def _strategy(match: Match, params: dict[str, Any]) -> str | None:
    """The ``SubgraphStrategy`` for the labels and types the plan reads, when the World filters any of them."""
    if match.scope is None:
        return None
    labels = {label for n in [match.start, *(h.node for h in match.hops)] for label in n.labels}
    types = {h.type for h in match.hops if h.type}

    def rules(found: list[ScopeRule], names: set[str]) -> list[ScopeRule]:
        return [r for r in found if r.name in names]

    vertices, edges = rules(match.scope.nodes, labels), rules(match.scope.edges, types)
    if not any(r.where for r in [*vertices, *edges]):
        return None
    parts = []
    for name, kept in (("vertices", vertices), ("edges", edges)):
        if kept:
            each = ", ".join(f"__.hasLabel({_s(r.name)}){_has(r.where, params)}" for r in kept)
            parts.append(f"{name}: __.or({each})")
    return f"g.withStrategies(SubgraphStrategy({', '.join(parts)}))"


def compile_match(match: Match) -> CompiledQuery:
    """The rendering of ``match`` as a traversal, with its values in ``params`` and the World's line named."""
    params: dict[str, Any] = {}
    strategy = _strategy(match, params)
    world = list(params)

    def node(n: MatchNode) -> str:
        return f".hasLabel({', '.join(_s(label) for label in n.labels)}){_has(n.where, params)}"

    lines = [strategy] if strategy else []
    lines.append(f"{'.' if strategy else 'g.'}V(){node(match.start)}.as('n0')")
    for i, hop in enumerate(match.hops, 1):
        if hop.anchor is not None:
            by = ".values({}).toLower()" if hop.fold else ".values({})"
            this, before = by.format(_s(hop.anchor[1])), by.format(_s(hop.anchor[0]))
            lines.append(f".V(){node(hop.node)}.as('n{i}').where('n{i}', eq('n{i - 1}')).by(__{this}).by(__{before})")
            continue
        edge, end = STEPS[hop.direction]
        lines.append(f".{edge}({_s(hop.type or '')}).as('r{i}').{end}(){node(hop.node)}.as('n{i}')")
    lines.append(f".limit({match.limit})")
    return CompiledQuery(
        protocol="gremlin",
        text="\n  ".join(lines),
        params=params,
        match=match,
        world_lines=[1] if strategy else [],
        world_params=world,
    )
