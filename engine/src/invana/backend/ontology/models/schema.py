"""The schema seam: whether Invana may change a database's schema, and how.

Invana never writes a customer's schema, so its own service manages nothing and every plan is unsupported. The
enterprise edition replaces ``services.schema`` with one that does, a driver per connector kind, and the model's
declared indexes and uniqueness constraints are then created through it. The rest stays here: what a model asks for
(``wanted_indexes``), the plan against what the database holds, the pre-check and the order of a publish. A
connection that is read only is never written through, whoever manages the schema::

    schema.manages(connector)                       # False in Invana
    result = await schema.apply(connector, changes) # AppliedChanges: what ran, and the one that failed
"""

from typing import Protocol

from invana.backend.connectors.guard import Guarded
from invana.backend.connectors.sources.graph.base import AppliedChanges, IndexChange
from invana.backend.connectors.tools import Kind, tools_of
from invana.backend.core.errors import ValidationFailed


class SchemaService(Protocol):
    """Creates indexes and constraints in a connector's database, for the kinds it has a driver for."""

    def manages(self, connector: Guarded) -> bool:
        """Whether this service changes the schema of ``connector``'s database."""
        ...

    async def apply(self, connector: Guarded, changes: list[IndexChange]) -> AppliedChanges:
        """Apply ``changes`` in order, stopping at the first that fails."""
        ...


class NoSchema:
    """Invana's own: it manages nothing."""

    def manages(self, connector: Guarded) -> bool:
        return False

    async def apply(self, connector: Guarded, changes: list[IndexChange]) -> AppliedChanges:
        raise ValidationFailed("Invana does not change a database's schema.")


NO_SCHEMA = NoSchema()


def is_read_only(connector: Guarded) -> bool:
    """Whether every tool of ``connector`` that creates, updates or deletes is off on its connection."""
    inner = connector.connector
    writes = [t for t in tools_of(type(inner), set(inner.manifest.capabilities)) if t.kind is not Kind.READ]
    return bool(writes) and not any(connector.access.allows(t) for t in writes)
