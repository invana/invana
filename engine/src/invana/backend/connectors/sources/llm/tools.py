"""An LLM provider's tools: what each covers on ``LlmProvider``, and who may call it by default.

Labelled once on the contract (``base.py``). ``generate`` covers ``generate``
and ``converse``; it names its LLM, so the guard checks that LLM's own switches
too and records each call with the LLM and its tokens.
"""

from invana.backend.access.roles import EVERYONE
from invana.backend.connectors.manifest import Capability
from invana.backend.connectors.tools import Kind, Tool

LIST_LLMS = Tool(
    "list_llms",
    "List LLMs",
    "The LLMs the provider offers, each pinned to its exact version.",
    Kind.READ,
    EVERYONE,
    needs=Capability.LLMS,
)
GENERATE = Tool(
    "generate",
    "Generate",
    "One answer, or one step of a conversation with tools, from one LLM that is in use, with the tokens it took.",
    Kind.READ,
    EVERYONE,
    needs=Capability.LLMS,
    llm_arg="llm",
)
