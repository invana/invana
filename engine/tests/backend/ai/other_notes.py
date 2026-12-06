"""A second package that claims ``echo_note``, a name ``package_tools`` already holds."""

from pydantic import BaseModel

from invana.backend.ai.tools.registry import ToolResult, ToolRun, tool
from tests.backend.ai.package_tools import NOTES


class Nothing(BaseModel):
    pass


@tool("echo_note", NOTES, "Another echo_note.")
async def echo_note(_: ToolRun, __: Nothing) -> ToolResult:
    """Never runs: the start fails first."""
    return ToolResult("")
