"""HTTP routes for Projects, staffing, and the derived plan (docs/for-developers/modules/work/spec.md).

GET/POST   /projects
GET/PATCH  /projects/{key}
DELETE     /projects/{key}
GET/POST   /projects/{key}/assignments
DELETE     /projects/{key}/assignments/{id}
GET        /projects/{key}/plan     the Plan tab and the Plan canvas, one call
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Path, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from invana.apps.agents.models import Agent
from invana.apps.graphs.deps import require_graph_member, resolve_graph_by_username_slug
from invana.apps.graphs.models import Graph, GraphMember
from invana.apps.projects import services
from invana.apps.projects.models import Project
from invana.apps.projects.schemas import (
    AssignmentCreate,
    AssignmentListResponse,
    AssignmentRead,
    PlanEdge,
    PlanTaskRead,
    ProjectCreate,
    ProjectListResponse,
    ProjectPlanResponse,
    ProjectRead,
    ProjectUpdate,
)
from invana.apps.work.models import Task, TaskDependency
from invana.apps.work.plan import derive
from invana.core.auth.deps import get_current_user
from invana.core.auth.models import User
from invana.core.db import get_session

projects_router = APIRouter(prefix="/api/v1/u/{username}/{graphSlug}/projects", tags=["projects"])


@projects_router.get("", response_model=ProjectListResponse)
async def list_projects(
    _: GraphMember = Depends(require_graph_member),
    graph: Graph = Depends(resolve_graph_by_username_slug),
    session: AsyncSession = Depends(get_session),
) -> ProjectListResponse:
    items = await services.list_projects(session, graph_id=graph.id)
    return ProjectListResponse(items=items, total=len(items))


@projects_router.post("", response_model=ProjectRead, status_code=status.HTTP_201_CREATED)
async def create_project(
    payload: ProjectCreate,
    _: GraphMember = Depends(require_graph_member),
    graph: Graph = Depends(resolve_graph_by_username_slug),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ProjectRead:
    project = await services.create_project(session, graph_id=graph.id, payload=payload, actor=user)
    await session.commit()
    await session.refresh(project)
    return ProjectRead.model_validate(project)


@projects_router.get("/{key}", response_model=ProjectRead)
async def get_project(
    key: str = Path(...),
    _: GraphMember = Depends(require_graph_member),
    graph: Graph = Depends(resolve_graph_by_username_slug),
    session: AsyncSession = Depends(get_session),
) -> ProjectRead:
    project = await services.get_or_404(session, key=key, graph_id=graph.id)
    return ProjectRead.model_validate(project)


@projects_router.patch("/{key}", response_model=ProjectRead)
async def update_project(
    payload: ProjectUpdate,
    key: str = Path(...),
    _: GraphMember = Depends(require_graph_member),
    graph: Graph = Depends(resolve_graph_by_username_slug),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> ProjectRead:
    project = await services.get_or_404(session, key=key, graph_id=graph.id)
    project = await services.update_project(session, project=project, payload=payload, actor=user)
    await session.commit()
    await session.refresh(project)
    return ProjectRead.model_validate(project)


@projects_router.delete("/{key}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_project(
    key: str = Path(...),
    _: GraphMember = Depends(require_graph_member),
    graph: Graph = Depends(resolve_graph_by_username_slug),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> Response:
    project = await services.get_or_404(session, key=key, graph_id=graph.id)
    await services.delete_project(session, project=project, actor=user)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@projects_router.get("/{key}/assignments", response_model=AssignmentListResponse)
async def list_assignments(
    key: str = Path(...),
    _: GraphMember = Depends(require_graph_member),
    graph: Graph = Depends(resolve_graph_by_username_slug),
    session: AsyncSession = Depends(get_session),
) -> AssignmentListResponse:
    project = await services.get_or_404(session, key=key, graph_id=graph.id)
    rows = await services.list_assignments(session, project=project)
    items = []
    for row, name in rows:
        read = AssignmentRead.model_validate(row)
        read.principal_name = name
        items.append(read)
    return AssignmentListResponse(items=items, total=len(items))


@projects_router.post("/{key}/assignments", response_model=AssignmentRead, status_code=status.HTTP_201_CREATED)
async def staff_project(
    payload: AssignmentCreate,
    key: str = Path(...),
    _: GraphMember = Depends(require_graph_member),
    graph: Graph = Depends(resolve_graph_by_username_slug),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> AssignmentRead:
    project = await services.get_or_404(session, key=key, graph_id=graph.id)
    row = await services.staff(session, project=project, payload=payload, actor=user)
    await session.commit()
    await session.refresh(row)
    return AssignmentRead.model_validate(row)


@projects_router.delete("/{key}/assignments/{assignment_id}", status_code=status.HTTP_204_NO_CONTENT)
async def unstaff_project(
    key: str = Path(...),
    assignment_id: str = Path(...),
    _: GraphMember = Depends(require_graph_member),
    graph: Graph = Depends(resolve_graph_by_username_slug),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> Response:
    project = await services.get_or_404(session, key=key, graph_id=graph.id)
    await services.unstaff(session, project=project, assignment_id=assignment_id, actor=user)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@projects_router.get("/{key}/plan", response_model=ProjectPlanResponse)
async def project_plan(
    key: str = Path(...),
    _: GraphMember = Depends(require_graph_member),
    graph: Graph = Depends(resolve_graph_by_username_slug),
    session: AsyncSession = Depends(get_session),
) -> ProjectPlanResponse:
    """Waves, blocked-by, the critical path and the edges — one call, because
    the Plan tab and the Plan canvas are two renderings of the same fact."""
    project = await services.get_or_404(session, key=key, graph_id=graph.id)
    return await build_plan(session, graph=graph, project=project)


async def build_plan(session: AsyncSession, *, graph: Graph, project: Project | None) -> ProjectPlanResponse:
    tasks = list(
        (
            await session.execute(
                select(Task).where(
                    Task.graph_id == graph.id,
                    Task.project_id == (project.id if project else None),
                )
            )
        )
        .scalars()
        .all()
    )
    ids = [t.id for t in tasks]
    edges: list[tuple[str, str]] = []
    external_ids: set[str] = set()
    if ids:
        rows = (
            await session.execute(
                select(TaskDependency.depends_on_id, TaskDependency.task_id).where(TaskDependency.task_id.in_(ids))
            )
        ).all()
        for depends_on_id, task_id in rows:
            edges.append((depends_on_id, task_id))
            if depends_on_id not in ids:
                external_ids.add(depends_on_id)

    # A cross-project dependency is allowed within a graph, so the plan has to
    # draw the other project's task too — greyed, with its project's key.
    external: list[Task] = []
    if external_ids:
        external = list((await session.execute(select(Task).where(Task.id.in_(list(external_ids))))).scalars().all())

    every = tasks + external
    derived = derive(
        [(t.id, t.status, t.due_at, t.created_at) for t in every],
        edges,
    )
    positions = derived.by_id()

    keys = await _project_keys(session, every)
    names = await _assignee_names(session, every)

    task_reads = [
        PlanTaskRead(
            id=t.id,
            title=t.title,
            status=t.status,
            assignee_kind=t.assignee_kind,
            assignee_id=t.assignee_id,
            assignee_name=names.get(t.assignee_id or ""),
            due_at=t.due_at,
            wave=positions[t.id].wave,
            order=positions[t.id].order,
            blocked_by=positions[t.id].blocked_by,
            critical=positions[t.id].critical,
            project_key=keys.get(t.project_id or ""),
        )
        for t in every
        if t.id in positions
    ]
    task_reads.sort(key=lambda t: t.order)
    return ProjectPlanResponse(
        project_key=project.key if project else None,
        tasks=task_reads,
        edges=[PlanEdge(source=a, target=b) for a, b in derived.edges],
        critical_path=derived.critical_path,
    )


async def _project_keys(session: AsyncSession, tasks: list[Task]) -> dict[str, str]:
    ids = {t.project_id for t in tasks if t.project_id}
    if not ids:
        return {}
    rows = (await session.execute(select(Project.id, Project.key).where(Project.id.in_(list(ids))))).all()
    return dict(rows)


async def _assignee_names(session: AsyncSession, tasks: list[Task]) -> dict[str, str]:
    user_ids = {t.assignee_id for t in tasks if t.assignee_kind == "user" and t.assignee_id}
    agent_ids = {t.assignee_id for t in tasks if t.assignee_kind == "agent" and t.assignee_id}
    out: dict[str, str] = {}
    if user_ids:
        rows = (await session.execute(select(User.id, User.username).where(User.id.in_(list(user_ids))))).all()
        out.update(dict(rows))
    if agent_ids:
        rows = (await session.execute(select(Agent.id, Agent.name).where(Agent.id.in_(list(agent_ids))))).all()
        out.update(dict(rows))
    return out
