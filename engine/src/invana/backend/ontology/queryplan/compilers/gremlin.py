"""The Gremlin compiler: the plan rendered as the traversal a Gremlin connector builds.

The connector builds the traversal itself from the resolved ``Match``
(``traverse`` in the Gremlin connector), so no query text reaches the server;
this renders the same steps for people, values as ``$params``::

    g.V().hasLabel('airport').has('code', eq($p0)).as('n0')
      .outE('route').as('r1').inV().hasLabel('airport').as('n1')
      .limit(25)
"""

import json
from typing import Any

from invana.backend.connectors.sources.graph.base import CompiledQuery, Match, MatchNode

OPS = {
    "eq": "eq",
    "ne": "neq",
    "lt": "lt",
    "lte": "lte",
    "gt": "gt",
    "gte": "gte",
    "in": "within",
    "contains": "containing",
}
STEPS = {"out": ("outE", "inV"), "in": ("inE", "outV"), "both": ("bothE", "otherV")}


def _s(name: str) -> str:
    return json.dumps(name).replace('"', "'")


def compile_match(match: Match) -> CompiledQuery:
    """The rendering of ``match`` as a traversal, with its values in ``params``."""
    params: dict[str, Any] = {}

    def node(n: MatchNode) -> str:
        text = f".hasLabel({', '.join(_s(label) for label in n.labels)})"
        for f in n.where:
            name = f"p{len(params)}"
            params[name] = f.value
            text += f".has({_s(f.key)}, {OPS[f.op]}(${name}))"
        return text

    lines = [f"g.V(){node(match.start)}.as('n0')"]
    for i, hop in enumerate(match.hops, 1):
        if hop.anchor is not None:
            by = ".values({}).toLower()" if hop.fold else ".values({})"
            this, before = by.format(_s(hop.anchor[1])), by.format(_s(hop.anchor[0]))
            lines.append(f".V(){node(hop.node)}.as('n{i}').where('n{i}', eq('n{i - 1}')).by(__{this}).by(__{before})")
            continue
        edge, end = STEPS[hop.direction]
        lines.append(f".{edge}({_s(hop.type or '')}).as('r{i}').{end}(){node(hop.node)}.as('n{i}')")
    lines.append(f".limit({match.limit})")
    return CompiledQuery(protocol="gremlin", text="\n  ".join(lines), params=params, match=match)
