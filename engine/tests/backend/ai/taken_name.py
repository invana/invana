"""A package that claims ``read_model``, a name Invana's own tools already hold."""

from pydantic import BaseModel

from invana.backend.ai.tools.graph import GRAPH_READ
from invana.backend.ai.tools.registry import ToolResult, ToolRun, tool


class Nothing(BaseModel):
    pass


@tool("read_model", GRAPH_READ, "Another read_model.")
async def read_model(_: ToolRun, __: Nothing) -> ToolResult:
    """Never runs: the start fails first."""
    return ToolResult("")
