"""Invana: an ontology-governed decision intelligence platform for humans and AI agents.

The package has three layers, and imports only flow downward:

- ``invana.api``: the HTTP edge (REST, SSE, MCP) over the backend.
- ``invana.cli``: the ``invana`` command line over the backend.
- ``invana.backend``: the SDK. Everything Invana does, with no HTTP in it.
"""

from importlib.metadata import version

__version__ = version("invana")
