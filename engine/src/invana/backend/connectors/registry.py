"""``connector_registry``: every installed connector, read from the manifests of the ``invana.connectors`` packages."""

from invana.backend.connectors.manifest import InstalledConnector, read_manifest
from invana.backend.core.registry import Registry

connector_registry: Registry[InstalledConnector] = Registry("invana.connectors", "connector kind", read_manifest)
