"""A package's tools, as an ``invana.tools`` entry point names them: one new tool, under a skill of its own."""

from pydantic import BaseModel

from invana.backend.ai.tools.registry import ToolResult, ToolRun, skill, tool

NOTES = skill("test.notes", "Notes")


class Note(BaseModel):
    text: str


@tool("echo_note", NOTES, "Answer the note back.")
async def echo_note(_: ToolRun, args: Note) -> ToolResult:
    """The note, as given."""
    return ToolResult(args.text)
