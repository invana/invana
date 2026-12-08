"""The assistant's system prompt, and the turns it remembers.

The prompt is Invana's core rules (``rules/core.md``: it reads through tools, it proposes and never writes, and it
reads a record's values only at the levels its access gives), then its product's rules (``explore.md``, ``model.md``,
``access.md`` or ``agents.md``), then what it starts with (the Graph's models and stitches, the person's policies or
their agents) and the page the person is on::

    text = system_prompt([RULES_DIR / "explore.md"], opening, page="Global model, airport selected")
    messages = [Message(role="system", text=text), *history(turns), Message(role="user", text=question)]
"""

import json
from pathlib import Path
from typing import Any

from invana.backend.boards.models import BoardOut
from invana.backend.connectors.sources.llm.base import Message

HISTORY_TURNS = 10  # answered turns sent again with each question, newest kept

RULES_DIR = Path(__file__).parent / "rules"
CORE = RULES_DIR / "core.md"  # Invana's core rules, first in every prompt

# What the LLM is told when a policy hides something from it: the same words whatever is hidden, never a name or count.
HIDDEN_NOTE = (
    "Some of this Graph is hidden from you by a policy. Do not assume it is empty and do not propose new models or "
    "types to work around it; tell the person you cannot reach it."
)


def system_prompt(rules: list[Path], opening: str, page: str | None = None) -> str:
    """The prompt: Invana's core rules, then ``rules`` (the product's), what the assistant starts with and the page
    the person is on."""
    lines = ["".join(p.read_text() for p in [CORE, *rules]), *filter(None, [opening])]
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
