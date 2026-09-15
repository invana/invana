"""Render a workflow spec as YAML.

A tiny emitter rather than a dependency: the spec grammar is dicts, lists,
strings, numbers and booleans, and nothing else can appear in it — the
validator sees to that. Reading YAML back is not needed anywhere, so a parser
would be a dependency for one direction of one endpoint.
"""

from __future__ import annotations

from typing import Any

from invana.apps.workflows.models import Workflow


def to_yaml(workflow: Workflow) -> str:
    doc = {
        "key": workflow.key,
        "version": workflow.version,
        "description": workflow.description,
        "source": workflow.source,
        "intents": list(workflow.intents or []),
        **(workflow.spec or {}),
    }
    return _emit(doc, 0).rstrip() + "\n"


def _emit(value: Any, indent: int) -> str:
    pad = "  " * indent
    if isinstance(value, dict):
        if not value:
            return f"{pad}{{}}\n"
        out = ""
        for key, item in value.items():
            if isinstance(item, dict | list) and item:
                out += f"{pad}{key}:\n{_emit(item, indent + 1)}"
            else:
                out += f"{pad}{key}: {_scalar(item)}\n"
        return out
    if isinstance(value, list):
        if not value:
            return f"{pad}[]\n"
        out = ""
        for item in value:
            if isinstance(item, dict):
                body = _emit(item, indent + 1)
                # First line of the mapping carries the dash.
                first, _, rest = body.partition("\n")
                out += f"{pad}- {first.strip()}\n" + (rest if rest else "")
            else:
                out += f"{pad}- {_scalar(item)}\n"
        return out
    return f"{pad}{_scalar(value)}\n"


def _scalar(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int | float):
        return str(value)
    text = str(value)
    if text == "" or any(c in text for c in ':#{}[]&*!|>%@`"\n') or text.strip() != text:
        return '"' + text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'
    return text
