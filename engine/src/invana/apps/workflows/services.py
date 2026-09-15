"""Library seeding, the DAG the canvas draws, pins, promotion, and YAML export."""

from __future__ import annotations

import re
from http import HTTPStatus
from typing import Any

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from invana.apps.agents.envelope import DEFAULT_REQUIRE
from invana.apps.agents.models import Agent, AgentStatus
from invana.apps.agents.registry import TEMPLATES
from invana.apps.graphs.models import Graph
from invana.apps.workflows.models import Workflow, WorkflowSource
from invana.core.auth.models import User
from invana.thinking.models import Thinking, ThinkingStep

_BINDING = re.compile(r"^\$\{steps\.([A-Za-z0-9_]+)\.([A-Za-z0-9_.]+)\}$")


async def ensure_seeded(session: AsyncSession, *, graph_id: str) -> None:
    """Load the registry's templates into this graph's library, idempotently.

    Seeded YAML still lives in the repo; the table exists so a **promoted**
    plan has somewhere to go and *used by* is a query rather than a scan of
    every envelope (docs/for-developers/modules/agents/spec.md).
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
    ``require`` rules
        `execute_graph_query` after `validate_query` (:data:`DEFAULT_REQUIRE`),
        resolved to the **nearest preceding** step of that task so branch A's
        execute requires branch A's validate. Drawn solid.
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

        for rule in DEFAULT_REQUIRE:
            if rule.get("task") != node["task"]:
                continue
            prior = _nearest_before(nodes, index, task=str(rule.get("after")))
            if prior and prior not in deps:
                deps[prior] = {"source": prior, "target": node["id"], "kind": "order", "label": "require"}

        if not deps and index and node["task"] not in seen_tasks:
            for sink in [p for p in placed if p not in has_successor]:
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


def _depth_of(nodes: list[dict], node_id: str) -> int:
    for node in nodes:
        if node["id"] == node_id:
            return int(node["depth"])
    return 0


async def run_stats(session: AsyncSession, *, graph_id: str, refs: list[str]) -> dict[str, dict]:
    """How often each library entry ran, and how often it **served**.

    The verdict is not on the thinking — it is the *Verify* step's output
    (``{"served": "yes" | "partial" | "no"}``, docs/for-developers/modules/agents/spec.md), which is the
    only place a deterministic check wrote it. Reading it from there keeps one
    definition of *served*: the same one the card's badge shows.
    """
    if not refs:
        return {}
    plan_refs = [f"template:{ref}" for ref in refs]
    thinkings = list(
        (
            await session.execute(
                select(Thinking.id, Thinking.plan_source, Thinking.queued_at).where(
                    Thinking.graph_id == graph_id, Thinking.plan_source.in_(plan_refs)
                )
            )
        ).all()
    )
    verdicts: dict[str, str] = {}
    if thinkings:
        rows = list(
            (
                await session.execute(
                    select(ThinkingStep.thinking_id, ThinkingStep.output).where(
                        ThinkingStep.thinking_id.in_([t.id for t in thinkings]),
                        ThinkingStep.task_key == "verify_result",
                    )
                )
            ).all()
        )
        for thinking_id, output in rows:
            served = (output or {}).get("served")
            if isinstance(served, str):
                verdicts[thinking_id] = served

    stats: dict[str, dict] = {ref: {"runs": 0, "served": 0, "verified": 0, "last_run_at": None} for ref in refs}
    for thinking in thinkings:
        ref = str(thinking.plan_source).removeprefix("template:")
        entry = stats.get(ref)
        if entry is None:
            continue
        entry["runs"] += 1
        verdict = verdicts.get(thinking.id)
        if verdict is not None:
            entry["verified"] += 1
            if verdict == "yes":
                entry["served"] += 1
        at = thinking.queued_at
        if at is not None and (entry["last_run_at"] is None or at > entry["last_run_at"]):
            entry["last_run_at"] = at
    for entry in stats.values():
        # A rate over *verified* runs, not over every run: a thinking that
        # failed before Verify has no verdict, and counting it as "not served"
        # would report a translation error as a bad workflow.
        entry["served_rate"] = (entry["served"] / entry["verified"]) if entry["verified"] else None
        entry["last_run_at"] = entry["last_run_at"].isoformat() if entry["last_run_at"] else None
    return stats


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
