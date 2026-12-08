"""Invana's tools, one module per skill and the ``propose`` tool, and its four built-in assistants; importing the
package registers them in ``registry.REGISTRY``, ``registry.SKILLS``, ``registry.KINDS`` and ``registry.BUILTINS``.

The order is the order the LLM is offered them: the Graph's reads, proposing, boards, files, datasets, then Access's
and Agents' reads; proposal kinds in the order of their skills: models (and publishing), loads, policies, agents. The
built-ins register in product order: Explore, Model, Access, Agents.
"""
# ruff: noqa: I001 — registration order is the order offered

from invana.backend.ai.tools import graph
from invana.backend.ai.tools import propose  # noqa: F401 — importing registers the tool
from invana.backend.ai.tools import model
from invana.backend.ai.tools import boards
from invana.backend.ai.tools import files
from invana.backend.ai.tools import datasets
from invana.backend.ai.tools import loads
from invana.backend.ai.tools import access
from invana.backend.ai.tools import agents
from invana.backend.ai.prompt import RULES_DIR
from invana.backend.ai.tools.registry import builtin

builtin(
    "explore",
    "Explore",
    (graph.GRAPH_READ, boards.BOARDS, model.MODEL_PROPOSE, files.FILES),
    RULES_DIR / "explore.md",
    graph.opening,
    graph=True,
)
builtin(
    "model",
    "Model",
    (graph.GRAPH_READ, model.MODEL_PROPOSE, datasets.DATASETS_READ, loads.LOADS_PROPOSE, files.FILES),
    RULES_DIR / "model.md",
    graph.opening,
    graph=True,
)
builtin(
    "access",
    "Access",
    (access.ACCESS_READ, access.ACCESS_PROPOSE, graph.GRAPH_READ),
    RULES_DIR / "access.md",
    access.opening,
    graph=False,
)
builtin(
    "agents",
    "Agents",
    (agents.AGENTS_READ, agents.AGENTS_PROPOSE, access.ACCESS_READ, graph.GRAPH_READ),
    RULES_DIR / "agents.md",
    agents.opening,
    graph=False,
)
