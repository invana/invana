"""The Invana SDK: every capability, with no HTTP.

Folders follow the layers of the code map, and every family extends one base
class (``Connector``, ``ModelProvider``, ``Tool``, ``Document``, ``Executor``, …):

- ``core``: config, logging, database, errors, the base ``Registry`` and events.
- ``access``: identity, authentication, the access record and budgets.
- ``connectors``: the data sources Invana reads (graph, SQL, time series,
  document, files) and MCP servers.
- ``providers``: the AI model providers and the roles that pick a model.
- ``ontology``: models, templates, Worlds and Lenses, source mappings, the
  QueryPlan gate and the thinking log.
- ``ai``: assistant profiles, extensions, the agent runtime and its tools.
- ``work``: projects, documents, tasks, triggers and the worker.
"""
