"""``connector_registry``: every installed connector kind, from the ``invana.connectors`` entry points."""

from invana.backend.connectors.base import Connector
from invana.backend.core.registry import Registry

connector_registry: Registry[type[Connector]] = Registry("invana.connectors", "connector kind")
