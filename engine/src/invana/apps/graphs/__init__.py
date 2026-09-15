"""graphs package — re-exports for convenient imports.

The package houses the Graph domain per docs/for-developers/modules/identity-and-access/spec.md:

- ``Graph`` — the container entity (unit of work).
- ``GraphConnection`` — 1:1 child of ``Graph``; the DB binding (renamed from
  the previous ``Graph`` model). Live connector instances are managed by
  ``GraphConnectionManager``.
- ``GraphMember`` — graph-scoped membership (binary; roles removed in
docs/for-developers/modules/identity-and-access/features/membership.md).
"""

from invana.apps.graphs.manager import GraphConnectionManager, GraphUnavailableError
from invana.apps.graphs.models import (
    Graph,
    GraphConnection,
    GraphMember,
    GraphStatus,
)
from invana.apps.graphs.store import GraphConnectionStore, GraphModelStore

__all__ = [
    "Graph",
    "GraphConnection",
    "GraphConnectionManager",
    "GraphConnectionStore",
    "GraphMember",
    "GraphModelStore",  # back-compat alias
    "GraphStatus",
    "GraphUnavailableError",
]
