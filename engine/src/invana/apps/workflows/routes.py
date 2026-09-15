"""HTTP routes for the workflow library (docs/for-developers/modules/agents/spec.md).

    GET  /workflows                 the library
    GET  /workflows/{key}           detail + used-by + the DAG the canvas draws
    GET  /workflows/{key}/runs      recent thinkings that ran it, with verdicts
    GET  /workflows/{key}/export    the spec as YAML
    POST /workflows/promote         a plan that served becomes a library entry

**Promote is the only write.** Authoring a workflow from scratch stays
post-1.0 — a spec drives dispatch, so authoring is an execution surface and
needs its own threat model (`mvp.md` § *Not in MVP*, docs/for-developers/modules/agents/spec.md). The panel
says so out loud rather than hiding the absence.
"""

from __future__ import annotations

from http import HTTPStatus

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from invana.apps.graphs.deps import require_graph_member, resolve_graph_by_username_slug
from invana.apps.graphs.models import Graph, GraphMember
from invana.apps.workflows.models import Workflow, WorkflowSource
from invana.apps.workflows.services import (
    dag_for,
    ensure_seeded,
    pinned_by,
    promote_plan,
    run_stats,
    to_yaml,
    used_by,
)
from invana.core.auth.deps import get_current_user
from invana.core.auth.models import User
from invana.core.db import get_session
from invana.core.events import actions
from invana.core.events.services import current_trace_id, emit_event
from invana.thinking.models import Thinking

workflows_router = APIRouter(prefix="/api/v1/u/{username}/{graphSlug}/workflows", tags=["workflows"])


class AgentChip(BaseModel):
    id: str
    name: str
    status: str


class WorkflowRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    key: str
    version: int
    description: str
    intents: list[str]
    source: str
    promoted_from_thinking_id: str | None
    spec: dict
    used_by: list[AgentChip] = []
    step_count: int = 0
    # Runs, and of those the ones a *Verify* step called served. A rate with no
    # verified run behind it is `null`, never 0% — "never asked" and "asked and
    # failed" are different facts (docs/for-developers/modules/agents/spec.md).
    runs: int = 0
    served_rate: float | None = None
    last_run_at: str | None = None


class WorkflowListResponse(BaseModel):
    items: list[WorkflowRead]
    total: int
    # Studio renders this verbatim in the panel's status bar. Stating the
    # deferral is the design (docs/for-developers/modules/explore/features/selection-and-the-panel.md, *not a gap*).
    authoring: str = "post-MVP"


class DagNode(BaseModel):
    id: str
    task: str
    label: str
    args: dict
    # Longest path from a root — the column the canvas draws this step in.
    # Two steps at the same depth are independent, which is the whole point of
    # drawing a partial order instead of the stored list.
    depth: int = 0
    # Which of this step's args the envelope fixed — as a **count**, never as a
    # claim: a pin lives on one agent's envelope, and a library entry is used
    # by N (docs/for-developers/modules/explore/features/selection-and-the-panel.md).
    pinned: list[str] = []
    pinned_by_count: int = 0
    pinned_by: list[AgentChip] = []


class DagEdge(BaseModel):
    source: str
    target: str
    # "order" (required sequence) or "binding" (${steps.X.y} feeds this step).
    kind: str
    label: str = ""


class WorkflowDetail(WorkflowRead):
    nodes: list[DagNode] = []
    edges: list[DagEdge] = []


class RunRow(BaseModel):
    thinking_id: str
    status: str
    served: str | None
    started_at: str | None


class PromoteRequest(BaseModel):
    thinking_id: str
    key: str = Field(..., min_length=1, max_length=64, pattern=r"^[a-z0-9][a-z0-9-]*$")
    description: str = ""
    intents: list[str] = Field(default_factory=list)


@workflows_router.get("", response_model=WorkflowListResponse)
async def list_workflows(
    _: GraphMember = Depends(require_graph_member),
    graph: Graph = Depends(resolve_graph_by_username_slug),
    session: AsyncSession = Depends(get_session),
) -> WorkflowListResponse:
    await ensure_seeded(session, graph_id=graph.id)
    await session.commit()
    rows = list(
        (
            await session.execute(
                select(Workflow).where(Workflow.graph_id == graph.id).order_by(Workflow.key, Workflow.version.desc())
            )
        )
        .scalars()
        .all()
    )
    stats = await run_stats(session, graph_id=graph.id, refs=[row.ref for row in rows])
    items: list[WorkflowRead] = []
    for row in rows:
        read = WorkflowRead.model_validate(row)
        read.step_count = len((row.spec or {}).get("steps") or [])
        read.used_by = [AgentChip(id=a.id, name=a.name, status=a.status) for a in await used_by(session, row)]
        _apply_stats(read, stats.get(row.ref))
        items.append(read)
    return WorkflowListResponse(items=items, total=len(items))


@workflows_router.get("/{key}", response_model=WorkflowDetail)
async def get_workflow(
    key: str = Path(...),
    version: int | None = Query(default=None),
    _: GraphMember = Depends(require_graph_member),
    graph: Graph = Depends(resolve_graph_by_username_slug),
    session: AsyncSession = Depends(get_session),
) -> WorkflowDetail:
    workflow = await _get_or_404(session, graph_id=graph.id, key=key, version=version)
    agents = await used_by(session, workflow)
    detail = WorkflowDetail.model_validate(workflow)
    detail.step_count = len((workflow.spec or {}).get("steps") or [])
    detail.used_by = [AgentChip(id=a.id, name=a.name, status=a.status) for a in agents]
    _apply_stats(detail, (await run_stats(session, graph_id=graph.id, refs=[workflow.ref])).get(workflow.ref))

    nodes, edges = dag_for(workflow)
    pins = pinned_by(workflow, agents)
    detail.nodes = [
        DagNode(
            id=n["id"],
            task=n["task"],
            label=n["label"],
            args=n["args"],
            depth=n["depth"],
            pinned=sorted(pins.get(n["task"], {}).get("args", [])),
            pinned_by_count=len(pins.get(n["task"], {}).get("agents", [])),
            pinned_by=[
                AgentChip(id=a.id, name=a.name, status=a.status) for a in pins.get(n["task"], {}).get("agents", [])
            ],
        )
        for n in nodes
    ]
    detail.edges = [DagEdge(**e) for e in edges]
    return detail


@workflows_router.get("/{key}/runs", response_model=list[RunRow])
async def workflow_runs(
    key: str = Path(...),
    version: int | None = Query(default=None),
    limit: int = Query(default=25, ge=1, le=100),
    _: GraphMember = Depends(require_graph_member),
    graph: Graph = Depends(resolve_graph_by_username_slug),
    session: AsyncSession = Depends(get_session),
) -> list[RunRow]:
    workflow = await _get_or_404(session, graph_id=graph.id, key=key, version=version)
    ref = f"template:{workflow.ref}"
    rows = list(
        (
            await session.execute(
                select(Thinking)
                .where(Thinking.graph_id == graph.id, Thinking.plan_source == ref)
                .order_by(Thinking.queued_at.desc())
                .limit(limit)
            )
        )
        .scalars()
        .all()
    )
    return [
        RunRow(
            thinking_id=t.id,
            status=t.status,
            served=((t.plan or {}).get("served")),
            started_at=t.started_at.isoformat() if t.started_at else None,
        )
        for t in rows
    ]


@workflows_router.get("/{key}/export")
async def export_workflow(
    key: str = Path(...),
    version: int | None = Query(default=None),
    _: GraphMember = Depends(require_graph_member),
    graph: Graph = Depends(resolve_graph_by_username_slug),
    session: AsyncSession = Depends(get_session),
) -> Response:
    """The surface form (docs/for-developers/modules/agents/spec.md, *one schema, two encodings*)."""
    workflow = await _get_or_404(session, graph_id=graph.id, key=key, version=version)
    body = to_yaml(workflow)
    return Response(
        content=body,
        media_type="application/yaml",
        headers={"Content-Disposition": f'attachment; filename="{workflow.key}@{workflow.version}.yaml"'},
    )


@workflows_router.post("/promote", response_model=WorkflowRead, status_code=status.HTTP_201_CREATED)
async def promote(
    payload: PromoteRequest,
    _: GraphMember = Depends(require_graph_member),
    graph: Graph = Depends(resolve_graph_by_username_slug),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> WorkflowRead:
    """Turn a plan that served into a library entry — the one write in MVP.

    This is the *review* stage of docs/for-developers/modules/workflows/features/promote-a-plan.md, applied to plans: a
    human decides that a
    generated shape is worth keeping, and it gets a key and a version so the
    next promotion is diffable against it.
    """
    workflow = await promote_plan(
        session,
        graph=graph,
        thinking_id=payload.thinking_id,
        key=payload.key,
        description=payload.description,
        intents=payload.intents,
        actor=user,
    )
    await emit_event(
        session,
        action=actions.WORKFLOW_PROMOTE,
        target_kind=actions.TARGET_WORKFLOW,
        target_id=workflow.id,
        graph_id=graph.id,
        thinking_id=payload.thinking_id,
        actor_id=user.id,
        details={"key": workflow.key, "version": workflow.version},
        trace_id=current_trace_id(),
    )
    await session.commit()
    await session.refresh(workflow)
    read = WorkflowRead.model_validate(workflow)
    read.step_count = len((workflow.spec or {}).get("steps") or [])
    return read


def _apply_stats(read: WorkflowRead, stats: dict | None) -> None:
    if not stats:
        return
    read.runs = int(stats["runs"])
    read.served_rate = stats["served_rate"]
    read.last_run_at = stats["last_run_at"]


async def _get_or_404(session: AsyncSession, *, graph_id: str, key: str, version: int | None) -> Workflow:
    await ensure_seeded(session, graph_id=graph_id)
    await session.commit()
    stmt = select(Workflow).where(Workflow.graph_id == graph_id, Workflow.key == key)
    if version is not None:
        stmt = stmt.where(Workflow.version == version)
    workflow = (await session.execute(stmt.order_by(Workflow.version.desc()))).scalars().first()
    if workflow is None:
        raise HTTPException(status_code=HTTPStatus.NOT_FOUND, detail=f"No workflow keyed '{key}'.")
    return workflow


__all__ = ["WorkflowSource", "workflows_router"]
