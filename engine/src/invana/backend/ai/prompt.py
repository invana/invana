"""The assistant's system prompt, and the turns it remembers.

The prompt names the Graph, lists its models by type name (each drawn as its draft
when it has one), the stitches between them and the page the person is on, then the
rules: it reads, it proposes and never writes, and it reads a record's values only at the levels its access gives::

    text = system_prompt(graph_name, overview, page="Global model, airport selected")
    messages = [Message(role="system", text=text), *history(turns), Message(role="user", text=question)]
"""

import json
from typing import Any

from invana.backend.boards.models import BoardOut
from invana.backend.connectors.sources.llm.base import Message

HISTORY_TURNS = 10  # answered turns sent again with each question, newest kept

RULES = """\
You help people understand and shape the ontology of this Graph: its models, their node and edge types, their \
properties, and the stitches that join models.
- You read through tools and answer briefly, in Markdown. Call a tool rather than guess.
- You never change anything yourself. To change a model or add a stitch, call propose; the person accepts or \
rejects each step.
- find_records answers how many records match and the first rows, each value at the level your access gives: \
the value, a stand-in such as PASSENGER_NAME_1, or nothing. Write a stand-in as it is; the person reads the real \
value. The person sees every matching row.
- Name types as Model.type when two models share a type name.
- Do not build a plan or a board on a deprecated type or property; if asked for one, say it is deprecated and \
offer another way.
- In Explore, answer a question on data with a board: create_board for a new topic, patch_board for a follow-up \
on the open board. The engine fills the panels; you never see their values.
- A node type whose nodes carry a latitude and a longitude property may declare geo {lat, lon}, which places them \
on a map; when a map or the type's place comes up and it has such a pair but no geo, propose geo as a \
node_type.change step.
"""


def system_prompt(graph: str, overview: dict[str, Any], page: str | None = None) -> str:
    """The prompt for ``graph``: the rules, then its models, stitches and the page the person is on."""
    lines = [RULES, f"Graph: {graph}"]
    for m in overview.get("models", []):
        state = f"v{m['active']} active" if m.get("active") else "not published"
        if m.get("draft"):
            state += f", v{m['draft']} draft"
        lines.append(f"- {m['model']} ({state}): {', '.join(m.get('node_types', [])) or 'no types yet'}")
        if m.get("more"):
            lines.append(f"  {m['more']}")
    for s in overview.get("stitches", []):
        lines.append(f"- stitch {s['kind']}: {s['from']} → {s['to']}")
    if page:
        lines.append(f"The person is on: {page}")
    return "\n".join(lines)


def board_text(board: BoardOut) -> str:
    """The open board as the LLM reads it: its id, title, World and spec, never a value."""
    spec = json.dumps(board.spec.model_dump(mode="json", exclude_defaults=True), ensure_ascii=False)
    return f"The open board {board.id}, {board.title!r}, in the World {board.world.name}: {spec}"


def history(turns: list[dict[str, Any]]) -> list[Message]:
    """The last answered turns as question and answer, oldest first."""
    messages: list[Message] = []
    for turn in turns[-HISTORY_TURNS:]:
        answer = "\n".join(b.get("text", "") for b in turn.get("blocks", []) if b.get("kind") == "text")
        messages += [Message(role="user", text=turn["question"]), Message(role="assistant", text=answer)]
    return messages


def context_text(context: list[dict[str, Any]]) -> str:
    """The context chips as a line before the question: what the person added for the assistant to look at."""
    if not context:
        return ""
    return "Looking at: " + "; ".join(f"{c.get('kind', 'item')} {c.get('label') or c.get('ref')}" for c in context)
