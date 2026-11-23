"""``fill_board``: a connector family's ``board.yml`` filled with its figures and use.

Each family ships one ``board.yml`` beside its contract (``sources/<family>/``)
with an ``overview`` and a ``usage`` tab: rows of panels, each naming a block and
the figures it shows, never a query. Filling puts in the connection's stored
``Stats`` and its ``Usage`` and returns the ``BoardSpec`` Studio draws with
``<Board>`` (``@invana/boards``), knowing nothing about the category::

    spec = fill_board(Family.GRAPH, "overview", stats=stats, usage=usage)
    spec["rows"][0]["panels"][0]   # {"kind": "grid", "title": "What it holds", "options": {"tiles": [...]}}

A ``grid`` shows the keys the data has; a panel left with nothing to show is
left out, and so is a row left with no panel.
"""

from enum import StrEnum
from functools import cache
from importlib import resources
from typing import Any, Literal

import yaml

from invana.backend.connectors.manifest import Category
from invana.backend.connectors.stats import Stats
from invana.backend.connectors.usage import Usage

Tab = Literal["overview", "usage"]


class Family(StrEnum):
    """The connector families, each with its own board; the folder under ``sources/`` that holds it."""

    GRAPH = "graph"
    DATASETS = "datasets"
    TOOLS = "tools"
    LLM = "llm"


FAMILY_OF = {
    Category.GRAPH_DATABASE: Family.GRAPH,
    Category.SQL_DATABASE: Family.DATASETS,
    Category.DOCUMENT_DATABASE: Family.DATASETS,
    Category.FILES: Family.DATASETS,
    Category.TOOLS: Family.TOOLS,
    Category.LLM_PROVIDER: Family.LLM,
}

USAGE_LABELS = {
    "calls": "Calls",
    "refused": "Refused",
    "failed": "Failed",
    "p50_ms": "p50",
    "p95_ms": "p95",
    "tokens_in": "Tokens in",
    "tokens_out": "Tokens out",
}
DURATIONS = {"p50_ms", "p95_ms"}
BYTES = {"store_bytes", "size_bytes"}


@cache
def board_file(family: Family) -> dict[str, Any]:
    """The family's ``board.yml``, read once."""
    text = (resources.files("invana.backend.connectors.sources") / family.value / "board.yml").read_text()
    return yaml.safe_load(text)


def _figure(key: str, value: Any) -> Any:
    if key in DURATIONS:
        return {"value": value, "type": "duration", "unit": "ms"}
    if key in BYTES:
        return {"value": value, "type": "quantity", "unit": "B"}
    return value


def _grid(panel: dict[str, Any], stats: Stats | None, usage: Usage | None) -> dict[str, Any] | None:
    tiles = []
    for key in panel["keys"]:
        if panel["from"] == "stats" and stats is not None and stats.has(key):
            figure = next(f for f in stats.figures if f.key == key)
            tile = {"label": figure.label, "value": _figure(key, figure.value)}
            if figure.caption:
                tile["delta"] = figure.caption
            tiles.append(tile)
        elif panel["from"] == "usage" and usage is not None and getattr(usage, key, None) is not None:
            tile = {"label": USAGE_LABELS[key], "value": _figure(key, getattr(usage, key))}
            if key == "refused" and usage.refused:
                tile["flag"] = True
            tiles.append(tile)
    return {"tiles": tiles} if tiles else None


def _usage_options(kind: str, key: str, usage: Usage) -> dict[str, Any] | None:
    held = getattr(usage, key, None)
    if not held:
        return None
    if kind == "timeseries":
        return {"series": [{"name": "Calls", "points": [[d.day.isoformat(), d.calls] for d in held]}]}
    if kind == "ranked":
        return {"items": [{"label": r.name, "value": r.calls, "muted": r.name == "other"} for r in held]}
    if kind == "table":
        return {
            "columns": [
                {"key": "at", "label": "When", "mono": True},
                {"key": "who", "label": "Who"},
                {"key": "tool", "label": "Tool", "mono": True},
                {"key": "why", "label": "Why"},
            ],
            "rows": [{"at": r.at.isoformat(), "who": r.who, "tool": r.tool, "why": r.why} for r in held],
            "noun": "refusals",
        }
    raise ValueError(f"A board block {kind!r} cannot show {key!r}.")


def _panel(panel: dict[str, Any], stats: Stats | None, usage: Usage | None) -> dict[str, Any] | None:
    kind = panel["block"]
    if kind == "grid":
        options = _grid(panel, stats, usage)
    elif panel["from"] == "usage" and usage is not None:
        options = _usage_options(kind, panel["key"], usage)
    else:
        options = None
    if options is None:
        return None
    filled: dict[str, Any] = {"kind": kind, "options": options}
    if "title" in panel:
        filled["title"] = panel["title"]
    return filled


def fill_board(family: Family, tab: Tab, *, stats: Stats | None, usage: Usage | None) -> dict[str, Any]:
    """The family's ``tab`` as a finished ``BoardSpec``; ``None`` data leaves out the panels that read it."""
    rows = []
    for row in board_file(family)[tab]["rows"]:
        panels = [p for p in (_panel(panel, stats, usage) for panel in row["panels"]) if p is not None]
        if panels:
            rows.append({"panels": panels})
    return {"rows": rows}
