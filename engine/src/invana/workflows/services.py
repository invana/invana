"""Library seeding, the DAG the canvas draws, pins, promotion, and YAML export."""

from __future__ import annotations

import re
from http import HTTPStatus
from itertools import pairwise
from typing import Any

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from invana.agents.models import Agent, AgentStatus
from invana.agents.registry import TEMPLATES
from invana.auth.models import User
from invana.graphs.models import Graph
from invana.thinking.models import Thinking
from invana.workflows.models import Workflow, WorkflowSource

_BINDING = re.compile(r"^\$\{steps\.([A-Za-z0-9_]+)\.([A-Za-z0-9_.]+)\}$")


async def ensure_seeded(session: AsyncSession, *, graph_id: str) -> None:
    """Load the registry's templates into this Atlas's library, idempotently.

    Seeded YAML still lives in the repo; the table exists so a **promoted**
    plan has somewhere to go and *used by* is a query rather than a scan of
    every envelope (RFC-051 § 11.9 D-E).
    """
    existing = {
        (key, version)
        for key, version in (
            await session.execute(select(Workflow.key, Workflow.version).where(Workflow.graph_id == graph_id))
        ).all()
    }
    for template in TEMPLATES.values():
        if (template.key, template.version) in existing:
            continue
        session.add(
            Workflow(
                graph_id=graph_id,
                key=template.key,
                version=template.version,
                description=template.description,
                spec={"steps": [dict(s) for s in template.steps]},
                intents=list(template.intents),
                source=WorkflowSource.seeded.value,
                created_by_kind="system",
            )
        )
    await session.flush()


async def used_by(session: AsyncSession, workflow: Workflow) -> list[Agent]:
    """The agents whose envelope lists this workflow.

    An envelope with **no** ``templates`` list permits every template, which is
    what the seeded Explorer relies on — so those agents count as users too.
    """
    agents = list(
        (
            await session.execute(
                select(Agent).where(
                    Agent.graph_id == workflow.graph_id,
                    Agent.status != AgentStatus.retired.value,
                )
            )
        )
        .scalars()
        .all()
    )
    out: list[Agent] = []
    for agent in agents:
        templates = (agent.workflow_spec or {}).get("templates")
        if templates is None or workflow.key in templates:
            out.append(agent)
    return out


def dag_for(workflow: Workflow) -> tuple[list[dict], list[dict]]:
    """Nodes and edges for the ``workflow`` canvas kind.

    Two kinds of edge, because they mean different things: **order** is "this
    must run first", **binding** is "this step consumes that step's output".
    Drawing them the same way would hide the second, which is the one a reader
    is usually trying to find.
    """
    steps = (workflow.spec or {}).get("steps") or []
    nodes = [
        {
            "id": str(s.get("id") or s.get("task")),
            "task": str(s.get("task") or ""),
            "label": str(s.get("label") or s.get("task") or ""),
            "args": dict(s.get("args") or {}),
        }
        for s in steps
    ]
    edges: list[dict] = []
    for previous, current in pairwise(nodes):
        edges.append({"source": previous["id"], "target": current["id"], "kind": "order", "label": ""})
    known = {n["id"] for n in nodes}
    for node in nodes:
        for arg, value in node["args"].items():
            if not isinstance(value, str):
                continue
            match = _BINDING.match(value)
            if match and match.group(1) in known:
                edges.append(
                    {
                        "source": match.group(1),
                        "target": node["id"],
                        "kind": "binding",
                        "label": f"{match.group(2)} → {arg}",
                    }
                )
    return nodes, edges


def pinned_by(workflow: Workflow, agents: list[Agent]) -> dict[str, dict[str, Any]]:
    """Which agents pin an arg on each task of this workflow.

    Returned per task rather than per workflow because that is the granularity
    the question is asked at — and returned as a **list of agents** so the UI
    can render a count and chips, never a singular claim that would be false
    the moment two agents pin the same thing (RFC-059 D2-D3).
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


async def promote_plan(
    session: AsyncSession,
    *,
    graph: Graph,
    thinking_id: str,
    key: str,
    description: str,
    intents: list[str],
    actor: User,
) -> Workflow:
    """A plan that served becomes a library entry, at the next free version."""
    thinking = await session.get(Thinking, thinking_id)
    if thinking is None or thinking.graph_id != graph.id:
        raise HTTPException(status_code=HTTPStatus.NOT_FOUND, detail="Thinking not found.")
    plan = thinking.plan or {}
    steps = plan.get("steps") or []
    if not steps:
        raise HTTPException(
            status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
            detail="That thinking has no plan to promote.",
        )

    latest = (
        await session.execute(
            select(Workflow.version)
            .where(Workflow.graph_id == graph.id, Workflow.key == key)
            .order_by(Workflow.version.desc())
            .limit(1)
        )
    ).scalar_one_or_none()

    workflow = Workflow(
        graph_id=graph.id,
        key=key,
        version=(latest or 0) + 1,
        description=description or f"Promoted from a plan that served on {thinking.queued_at:%Y-%m-%d}.",
        spec={"steps": steps},
        intents=intents,
        source=WorkflowSource.promoted.value,
        promoted_from_thinking_id=thinking.id,
        created_by_kind="user",
        created_by_id=actor.id,
    )
    session.add(workflow)
    await session.flush()
    return workflow


# ── YAML export ──────────────────────────────────────────────────────────────
#
# A tiny emitter rather than a dependency: the spec grammar is dicts, lists,
# strings, numbers and booleans, and nothing else can appear in it — the
# validator sees to that. Reading YAML back is not needed anywhere, so a parser
# would be a dependency for one direction of one endpoint.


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
