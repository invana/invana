"""HTTP routes for Tasks (docs/for-developers/modules/work/spec.md).

    GET/POST                /tasks
    GET/PATCH/DELETE        /tasks/{id}
    POST                    /tasks/{id}/start · /result · /accept · /reject · /cancel · /answer
    POST/DELETE             /tasks/{id}/dependencies
    GET                     /tasks/{id}/activity

**`accept` takes a ``user`` dependency and nothing else calls it.** That is how
"an agent cannot accept its own task" is enforced — by there being no path, not
by a check an agent-side caller could route around.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Path, Query, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from invana.apps.agents.models import Agent
from invana.apps.graphs.deps import require_graph_member, resolve_graph_by_username_slug
from invana.apps.graphs.models import Graph, GraphMember
from invana.apps.projects.models import Project
from invana.apps.work import services
from invana.apps.work.activity import task_activity
from invana.apps.work.models import Task, TaskStatus
from invana.apps.work.schemas import (
    DependencyCreate,
    TaskActivityResponse,
    TaskCreate,
    TaskListResponse,
    TaskRead,
    TaskRejectRequest,
    TaskResultRequest,
    TaskUpdate,
)
from invana.core.auth.deps import get_current_user
from invana.core.auth.models import User
from invana.core.db import get_session
from invana.core.events.models import ActorKind
from invana.thinking.models import Thinking

tasks_router = APIRouter(prefix="/api/v1/u/{username}/{graphSlug}/tasks", tags=["tasks"])


async def _read(session: AsyncSession, task: Task) -> TaskRead:
    read = TaskRead.model_validate(task)
    if task.project_id:
        project = await session.get(Project, task.project_id)
        read.project_key = project.key if project else None
    if task.assignee_id:
        if task.assignee_kind == "agent":
            agent = await session.get(Agent, task.assignee_id)
            read.assignee_name = agent.name if agent else None
        else:
            user = await session.get(User, task.assignee_id)
            read.assignee_name = user.username if user else None
    read.depends_on = await services.dependencies_of(session, task.id)
    read.blocks = await services.dependants_of(session, task.id)
    read.sub_task_ids = list((await session.execute(select(Task.id).where(Task.parent_id == task.id))).scalars().all())
    read.thinking_ids = list(
        (await session.execute(select(Thinking.id).where(Thinking.task_id == task.id).order_by(Thinking.queued_at)))
        .scalars()
        .all()
    )
    return read


@tasks_router.get("", response_model=TaskListResponse)
async def list_tasks(
    project: str | None = Query(default=None, description="Project key."),
    assignee: str | None = Query(default=None),
    task_status: list[str] | None = Query(default=None, alias="status"),
    parent: str | None = Query(default=None),
    _: GraphMember = Depends(require_graph_member),
    graph: Graph = Depends(resolve_graph_by_username_slug),
    session: AsyncSession = Depends(get_session),
) -> TaskListResponse:
    project_id: str | None = None
    if project:
        from invana.apps.projects import services as project_services

        project_id = (await project_services.get_or_404(session, key=project, graph_id=graph.id)).id
    tasks = await services.list_tasks(
        session,
        graph_id=graph.id,
        project_id=project_id,
        assignee_id=assignee,
        status=task_status,
        parent_id=parent,
    )
    items = [await _read(session, t) for t in tasks]
    return TaskListResponse(items=items, total=len(items))


@tasks_router.post("", response_model=TaskRead, status_code=status.HTTP_201_CREATED)
async def create_task(
    payload: TaskCreate,
    _: GraphMember = Depends(require_graph_member),
    graph: Graph = Depends(resolve_graph_by_username_slug),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> TaskRead:
    task = await services.create_task(session, graph=graph, payload=payload, actor=user)
    await session.commit()
    await session.refresh(task)
    return await _read(session, task)


@tasks_router.get("/{task_id}", response_model=TaskRead)
async def get_task(
    task_id: str = Path(...),
    _: GraphMember = Depends(require_graph_member),
    graph: Graph = Depends(resolve_graph_by_username_slug),
    session: AsyncSession = Depends(get_session),
) -> TaskRead:
    task = await services.get_or_404(session, task_id=task_id, graph_id=graph.id)
    return await _read(session, task)


@tasks_router.patch("/{task_id}", response_model=TaskRead)
async def update_task(
    payload: TaskUpdate,
    task_id: str = Path(...),
    _: GraphMember = Depends(require_graph_member),
    graph: Graph = Depends(resolve_graph_by_username_slug),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> TaskRead:
    task = await services.get_or_404(session, task_id=task_id, graph_id=graph.id)
    task = await services.update_task(session, graph=graph, task=task, payload=payload, actor=user)
    await session.commit()
    await session.refresh(task)
    return await _read(session, task)


@tasks_router.delete("/{task_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_task(
    task_id: str = Path(...),
    _: GraphMember = Depends(require_graph_member),
    graph: Graph = Depends(resolve_graph_by_username_slug),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> Response:
    task = await services.get_or_404(session, task_id=task_id, graph_id=graph.id)
    await services.cancel(session, graph=graph, task=task, actor=user)
    await session.delete(task)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@tasks_router.post("/{task_id}/start", response_model=TaskRead)
async def start_task(
    task_id: str = Path(...),
    _: GraphMember = Depends(require_graph_member),
    graph: Graph = Depends(resolve_graph_by_username_slug),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> TaskRead:
    """A human picking up a task they were assigned. An agent's start is
    implicit in the assignment — it has nothing to click."""
    task = await services.get_or_404(session, task_id=task_id, graph_id=graph.id)
    if task.status == TaskStatus.blocked.value:
        return await _read(session, task)
    task.status = TaskStatus.in_progress.value
    await session.commit()
    return await _read(session, task)


@tasks_router.post("/{task_id}/result", response_model=TaskRead)
async def post_result(
    payload: TaskResultRequest,
    task_id: str = Path(...),
    _: GraphMember = Depends(require_graph_member),
    graph: Graph = Depends(resolve_graph_by_username_slug),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> TaskRead:
    task = await services.get_or_404(session, task_id=task_id, graph_id=graph.id)
    task = await services.post_result(
        session,
        graph=graph,
        task=task,
        payload=payload,
        actor_kind=ActorKind.user,
        actor_id=user.id,
        actor_name=user.username,
    )
    await session.commit()
    return await _read(session, task)


@tasks_router.post("/{task_id}/accept", response_model=TaskRead)
async def accept_task(
    task_id: str = Path(...),
    _: GraphMember = Depends(require_graph_member),
    graph: Graph = Depends(resolve_graph_by_username_slug),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> TaskRead:
    task = await services.get_or_404(session, task_id=task_id, graph_id=graph.id)
    task = await services.accept(session, graph=graph, task=task, actor=user)
    await session.commit()
    return await _read(session, task)


@tasks_router.post("/{task_id}/reject", response_model=TaskRead)
async def reject_task(
    payload: TaskRejectRequest,
    task_id: str = Path(...),
    _: GraphMember = Depends(require_graph_member),
    graph: Graph = Depends(resolve_graph_by_username_slug),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> TaskRead:
    task = await services.get_or_404(session, task_id=task_id, graph_id=graph.id)
    task = await services.reject(session, graph=graph, task=task, note=payload.note, actor=user)
    await services.reopen_dependants(session, task=task)
    await session.commit()
    return await _read(session, task)


@tasks_router.post("/{task_id}/cancel", response_model=TaskRead)
async def cancel_task(
    task_id: str = Path(...),
    _: GraphMember = Depends(require_graph_member),
    graph: Graph = Depends(resolve_graph_by_username_slug),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> TaskRead:
    task = await services.get_or_404(session, task_id=task_id, graph_id=graph.id)
    task = await services.cancel(session, graph=graph, task=task, actor=user)
    await session.commit()
    return await _read(session, task)


@tasks_router.post("/{task_id}/dependencies", response_model=TaskRead, status_code=status.HTTP_201_CREATED)
async def add_dependency(
    payload: DependencyCreate,
    task_id: str = Path(...),
    _: GraphMember = Depends(require_graph_member),
    graph: Graph = Depends(resolve_graph_by_username_slug),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> TaskRead:
    """The Plan canvas's one write. A cycle comes back as a 422 that **names
    the loop** — nothing is drawn, and the user can see why."""
    task = await services.get_or_404(session, task_id=task_id, graph_id=graph.id)
    await services.add_dependency(session, graph=graph, task=task, payload=payload, actor=user)
    await session.commit()
    await session.refresh(task)
    return await _read(session, task)


@tasks_router.delete("/{task_id}/dependencies/{depends_on_id}", response_model=TaskRead)
async def remove_dependency(
    task_id: str = Path(...),
    depends_on_id: str = Path(...),
    _: GraphMember = Depends(require_graph_member),
    graph: Graph = Depends(resolve_graph_by_username_slug),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> TaskRead:
    task = await services.get_or_404(session, task_id=task_id, graph_id=graph.id)
    await services.remove_dependency(session, graph=graph, task=task, depends_on_id=depends_on_id, actor=user)
    await session.commit()
    await session.refresh(task)
    return await _read(session, task)


@tasks_router.get("/{task_id}/activity", response_model=TaskActivityResponse)
async def get_task_activity(
    task_id: str = Path(...),
    _: GraphMember = Depends(require_graph_member),
    graph: Graph = Depends(resolve_graph_by_username_slug),
    session: AsyncSession = Depends(get_session),
) -> TaskActivityResponse:
    await services.get_or_404(session, task_id=task_id, graph_id=graph.id)
    return await task_activity(session, task_id=task_id)
