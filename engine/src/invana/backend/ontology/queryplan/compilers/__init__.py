"""Compile a resolved plan for a Graph's protocol: Cypher text, or the Gremlin traversal rendered.

Both keep every value a parameter; neither takes free text::

    compiled = compile_match("cypher", resolved.match)
"""

from invana.backend.connectors.sources.graph.base import CompiledQuery, Match, MatchAggregate
from invana.backend.core.errors import ValidationFailed
from invana.backend.ontology.queryplan.compilers import cypher, gremlin


def compile_match(protocol: str, match: Match) -> CompiledQuery:
    """The ``CompiledQuery`` for ``match`` on a ``cypher`` or ``gremlin`` database."""
    if protocol == "cypher":
        return cypher.compile_match(match)
    if protocol == "gremlin":
        return gremlin.compile_match(match)
    raise ValidationFailed(f"A QueryPlan cannot run on a {protocol} database.")


def compile_aggregate(protocol: str, match: Match, aggregate: MatchAggregate) -> CompiledQuery:
    """The ``CompiledQuery`` of an aggregate over ``match`` on a ``cypher`` or ``gremlin`` database."""
    if protocol == "cypher":
        return cypher.compile_aggregate(match, aggregate)
    if protocol == "gremlin":
        return gremlin.compile_aggregate(match, aggregate)
    raise ValidationFailed(f"A QueryPlan cannot run on a {protocol} database.")
