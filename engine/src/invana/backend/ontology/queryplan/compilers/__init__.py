"""Compile a resolved plan for a Graph's connector: Cypher text, or the Gremlin traversal rendered.

Both keep every value a parameter; neither takes free text::

    compiled = compile_match(connector, resolved.match)
"""

from typing import TYPE_CHECKING

from invana.backend.connectors.sources.graph.base import CompiledQuery, Match, MatchAggregate
from invana.backend.core.errors import ValidationFailed
from invana.backend.ontology.queryplan.compilers import cypher, gremlin

if TYPE_CHECKING:
    from invana.backend.connectors.guard import Guarded


def compile_match(connector: Guarded, match: Match) -> CompiledQuery:
    """The ``CompiledQuery`` for ``match`` on ``connector``'s ``cypher`` or ``gremlin`` database."""
    protocol = connector.manifest.protocol
    if protocol == "cypher":
        return cypher.compile_match(match, connector.node_id)
    if protocol == "gremlin":
        return gremlin.compile_match(match)
    raise ValidationFailed(f"A QueryPlan cannot run on a {protocol} database.")


def compile_aggregate(connector: Guarded, match: Match, aggregate: MatchAggregate) -> CompiledQuery:
    """The ``CompiledQuery`` of an aggregate over ``match`` on ``connector``'s ``cypher`` or ``gremlin`` database."""
    protocol = connector.manifest.protocol
    if protocol == "cypher":
        return cypher.compile_aggregate(match, aggregate, connector.node_id)
    if protocol == "gremlin":
        return gremlin.compile_aggregate(match, aggregate)
    raise ValidationFailed(f"A QueryPlan cannot run on a {protocol} database.")
