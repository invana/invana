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

from invana.backend.connectors.sources.graph.base import (
    CompiledQuery,
    Match,
    MatchAggregate,
    MatchAll,
    MatchAny,
    MatchCondition,
    MatchMeasure,
    MatchNode,
    ScopeRule,
)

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


def _condition(c: MatchCondition, params: dict[str, Any]) -> str:
    """``c`` as steps on ``__``: ``.has(…)`` for a leaf, ``.and(…)`` or ``.or(…)`` for a group."""
    if isinstance(c, MatchAll | MatchAny):
        step, each = ("and", c.all) if isinstance(c, MatchAll) else ("or", c.any)
        return f".{step}({', '.join(f'__{_condition(one, params)}' for one in each)})"
    name = f"p{len(params)}"
    params[name] = c.value
    has = f".has({_s(c.key)}, {OPS[c.op]}(${name}))"
    return f".or(__{has}, __.hasNot({_s(c.key)}))" if c.or_missing else has


def _has(where: list[MatchCondition], params: dict[str, Any]) -> str:
    return "".join(_condition(c, params) for c in where)


def _strategy(match: Match, params: dict[str, Any]) -> str | None:
    """The ``SubgraphStrategy`` for the labels and types the plan reads, when the World filters any of them."""
    if match.scope is None:
        return None
    labels = {label for n in [match.start, *(h.node for h in match.hops)] for label in n.labels}
    types = {h.type for h in match.hops if h.type}

    def rules(found: list[ScopeRule], names: set[str]) -> list[ScopeRule]:
        return [r for r in found if r.name in names]

    vertices, edges = rules(match.scope.nodes, labels), rules(match.scope.edges, types)
    members = match.scope.members
    if members is None and not any(r.where for r in [*vertices, *edges]):
        return None
    parts = []
    for name, kept in (("vertices", vertices), ("edges", edges)):
        if kept:
            each = ", ".join(f"__.hasLabel({_s(r.name)}){_has(r.where, params)}" for r in kept)
            either = f"__.or({each})"
            if name == "vertices" and members is not None:
                key = f"p{len(params)}"
                params[key] = members
                either = f"__.hasId(within(${key})).and({either})"
            parts.append(f"{name}: {either}")
    return f"g.withStrategies(SubgraphStrategy({', '.join(parts)}))"


def _lines(match: Match, params: dict[str, Any]) -> tuple[list[str], list[str]]:
    """The traversal's lines, and the names of the params the World's Scope added."""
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
        crossed = f".{edge}({_s(hop.type or '')}){_has(hop.edge_where, params)}"
        lines.append(f"{crossed}.as('r{i}').{end}(){node(hop.node)}.as('n{i}')")
    return lines, world


def compile_match(match: Match) -> CompiledQuery:
    """The rendering of ``match`` as a traversal, with its values in ``params`` and the World's line named."""
    params: dict[str, Any] = {}
    lines, world = _lines(match, params)
    lines.append(f".limit({match.limit})")
    return CompiledQuery(
        protocol="gremlin",
        text="\n  ".join(lines),
        params=params,
        match=match,
        world_lines=[1] if match.scope is not None and world_filtered(lines) else [],
        world_params=world,
    )


def world_filtered(lines: list[str]) -> bool:
    """Whether the first line is the ``SubgraphStrategy``."""
    return lines[0].startswith("g.withStrategies")


def value_step(m: MatchMeasure, *, counted: bool = False) -> str:
    """The step reducing a group's paths to measure ``m``; ``counted`` the values it found rather than their sum."""
    if m.fn == "count":
        return ".count()"
    values = f".select('n{m.at}').values({_s(m.key or '')})"
    step = "sum" if m.fn == "avg" else m.fn
    return f"{values}.count()" if counted else f"{values}.{step}()"


def compile_aggregate(match: Match, aggregate: MatchAggregate) -> CompiledQuery:
    """The rendering of an aggregate over ``match``: the traversal once, then each column's ``group()`` tail.

    Gremlin reduces one thing per ``group()``, so each measure is its own tail; the connector runs them and the
    engine joins the answers by group. A path with no group value is left out.
    """
    params: dict[str, Any] = {}
    lines, world = _lines(match, params)
    group = aggregate.group
    if group is not None:
        lines.append(f".where(__.select('n{group.at}').has({_s(group.key)}))")
    by = f".by(__.select('n{group.at}').values({_s(group.key)}))" if group else ""
    for column, m, counted in aggregate.columns():
        step = value_step(m, counted=counted) if m else ".count()"
        tail = f".group(){by}.by(__{step})" if group else step
        lines.append(f"{tail}  // {column}")
    return CompiledQuery(
        protocol="gremlin",
        text="\n  ".join(lines),
        params=params,
        match=match,
        aggregate=aggregate,
        world_lines=[1] if world_filtered(lines) else [],
        world_params=world,
    )
