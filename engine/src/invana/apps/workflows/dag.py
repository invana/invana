"""The DAG a workflow spec describes, and who pins what on it.

Pure — no session, no rules about who may do anything. An algorithm, so it keeps
its own name rather than a role's (migration-plan §4.1).
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from invana.apps.agents.models import Agent
from invana.apps.workflows.models import Workflow

# `${steps.<step>.<field>}` — a step arg that reads an earlier step's output.
_BINDING = re.compile(r"^\$\{steps\.([A-Za-z0-9_]+)\.([A-Za-z0-9_.]+)\}$")


def dag_for(
    workflow: Workflow, *, requires: Mapping[str, tuple[str, ...]] | None = None
) -> tuple[list[dict], list[dict]]:
    """Nodes and edges for the ``workflow`` canvas kind.

    **The picture is the partial order, not the list.** A spec is stored as an
    ordered list because the interpreter walks it in order — but "runs at index
    4" is not the same claim as "must run after index 3", and drawing the list
    as a chain asserts the second. On ``nl-compare`` that chain would say
    *Translate B requires Execute A*, which is false: the two readings of the
    graph are independent, and the list order between them is an artefact of
    having to write them down in some order.

    So a step's predecessors are derived from what actually constrains it:

    ``${steps.X.y}`` bindings
        X's output feeds this step — the strongest possible dependency, and the
        one a reader is usually looking for. Drawn dashed, labelled with the
        field it carries.
    ``requires`` on the catalogue entry
        `execute_graph_query` after `validate_query`, resolved to the **nearest
        preceding** step of that task so branch A's execute requires branch A's
        validate. Drawn solid. Passed in as ``{task: (required, …)}`` because
        the declaration is band 3 and this module is band 2
        (docs/for-developers/orchestration.md §0.6).
    the sequence, as a fallback
        A step that binds nothing and requires nothing still has to come after
        the work it summarises — *Project* and *Verify* are the cases. It is
        joined to every current **sink**, which is what makes two branches
        converge rather than dangle.

    The one exception to the fallback: a dependency-free step whose task has
    already appeared is a **new branch**, not a continuation (Translate B). It
    is a root, and the DAG forks the way the workflow actually does.

    Returns ``(nodes, edges)``; each node carries the ``depth`` (longest path
    from a root) the canvas lays out as its column.
    """
    steps = (workflow.spec or {}).get("steps") or []
    nodes = [
        {
            "id": str(s.get("id") or s.get("task")),
            "task": str(s.get("task") or ""),
            "label": str(s.get("label") or s.get("task") or ""),
            "args": dict(s.get("args") or {}),
            "depth": 0,
        }
        for s in steps
    ]
    edges: list[dict] = []
    seen_tasks: set[str] = set()
    # Ids already drawn, and the ones that something else already runs after —
    # their difference is the frontier a fallback step joins to.
    placed: list[str] = []
    has_successor: set[str] = set()

    for index, node in enumerate(nodes):
        deps: dict[str, dict] = {}

        for arg, value in node["args"].items():
            if not isinstance(value, str):
                continue
            match = _BINDING.match(value)
            if match and match.group(1) in placed:
                field = match.group(2)
                deps[match.group(1)] = {
                    "source": match.group(1),
                    "target": node["id"],
                    "kind": "binding",
                    # `query → query` says nothing twice; when the field keeps
                    # its name across the binding, the name is the whole label.
                    "label": field if field == arg else f"{field} → {arg}",
                }

        sinks = [p for p in placed if p not in has_successor]
        for required in (requires or {}).get(node["task"], ()):
            # Every open branch running the required task, not just the nearest:
            # branch A's execute takes branch A's validate, but *Project* — which
            # summarises both readings — takes both executes. Falling back to the
            # nearest when nothing is open keeps a required step that something
            # else already consumed from dangling.
            priors = [p for p in sinks if _task_of(nodes, p) == required] or [
                _nearest_before(nodes, index, task=required)
            ]
            for prior in priors:
                if prior and prior not in deps:
                    deps[prior] = {"source": prior, "target": node["id"], "kind": "order", "label": "require"}

        if not deps and index and node["task"] not in seen_tasks:
            for sink in sinks:
                deps[sink] = {"source": sink, "target": node["id"], "kind": "order", "label": ""}

        for source, edge in deps.items():
            edges.append(edge)
            has_successor.add(source)
            node["depth"] = max(node["depth"], _depth_of(nodes, source) + 1)

        seen_tasks.add(node["task"])
        placed.append(node["id"])

    return nodes, edges


def _nearest_before(nodes: list[dict], index: int, *, task: str) -> str | None:
    """The closest earlier step running ``task`` — branch A's, not branch B's."""
    for node in reversed(nodes[:index]):
        if node["task"] == task:
            return str(node["id"])
    return None


def _task_of(nodes: list[dict], node_id: str) -> str:
    for node in nodes:
        if node["id"] == node_id:
            return str(node["task"])
    return ""


def _depth_of(nodes: list[dict], node_id: str) -> int:
    for node in nodes:
        if node["id"] == node_id:
            return int(node["depth"])
    return 0


def pinned_by(workflow: Workflow, agents: list[Agent]) -> dict[str, dict[str, Any]]:
    """Which agents pin an arg on each task of this workflow.

    Returned per task rather than per workflow because that is the granularity
    the question is asked at — and returned as a **list of agents** so the UI
    can render a count and chips, never a singular claim that would be false
    the moment two agents pin the same thing
    (docs/for-developers/modules/explore/features/selection-and-the-panel.md-D3).
    """
    out: dict[str, dict[str, Any]] = {}
    for agent in agents:
        pins = (agent.workflow_spec or {}).get("pins") or {}
        for task, args in pins.items():
            if not isinstance(args, dict) or not args:
                continue
            entry = out.setdefault(task, {"args": set(), "agents": []})
            entry["args"].update(args)
            entry["agents"].append(agent)
    return out
