"""Recounting a Graph's drift and conformance after its database or a model changed, whoever changed it.

A publish by hand and one the person accepts from the assistant end the same way: the counts the Model and Health
pages read are worked out again. A source that does not answer leaves the last counts and is logged, never raised,
so the change itself stands::

    await recount_drift(session, graph, connector, schema)          # after an index is adopted, dropped or repaired
    await recount_after_publish(session, graph, connector, schema)  # drift, conformance, then the stitches' crossings
"""

from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.connectors.guard import Guarded
from invana.backend.core.errors import InvanaError
from invana.backend.core.logging import get_logger
from invana.backend.graphs.graphs import Graph
from invana.backend.ontology import conformance
from invana.backend.ontology.introspect import drift
from invana.backend.ontology.models.schema import SchemaService
from invana.backend.ontology.stitches import recount_stitches

log = get_logger(__name__)


async def recount_drift(session: AsyncSession, graph: Graph, connector: Guarded | None, schema: SchemaService) -> None:
    """Recount drift after a change to the database; a source that does not answer leaves the last counts."""
    if connector is None:
        return
    try:
        await drift(session, graph, connector, schema)
    except InvanaError as error:
        log.warning("drift_refresh_failed", graph=graph.name, error=error.detail)


async def recount_after_publish(
    session: AsyncSession, graph: Graph, connector: Guarded | None, schema: SchemaService
) -> None:
    """Recount drift, conformance and the stitches' crossings after a publish; an unanswering source leaves the last."""
    await recount_drift(session, graph, connector, schema)
    if connector is None:
        return
    try:
        await conformance.check(session, graph, connector)
    except InvanaError as error:
        log.warning("conformance_refresh_failed", graph=graph.name, error=error.detail)
    await recount_stitches(session, graph, connector)
