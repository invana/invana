"""Service layer for Tasks — the status machine, dependencies, and the trace.

The two rules that shape everything here:

1. **An agent never marks its own task done.** It posts a result → ``review``;
   a ``user`` principal accepts. That is the governance seam, and the capture
   signal the learning loop reads (docs/for-developers/modules/work/spec.md,
   docs/for-developers/modules/agents/spec.md).
2. **Assignment opens exactly one thinking.** A Task is worked *through*
   thoughts, never run — so there is no second execution path to keep in step
   with the session one (R1).
"""

from __future__ import annotations

from datetime import UTC, datetime
from http import HTTPStatus

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from invana.apps.agents import services as agent_services
from invana.apps.agents.models import Agent
from invana.apps.graphs.models import Graph, GraphMember
from invana.apps.projects import services as project_services
from invana.apps.projects.models import Project
from invana.apps.work.models import (
    MAX_TASK_DEPTH,
    OPEN_TASK_STATUSES,
    Task,
    TaskDependency,
    TaskStatus,
)
from invana.apps.work.plan import DependencyCycle, assert_acyclic
from invana.apps.work.schemas import DependencyCreate, TaskCreate, TaskResultRequest, TaskUpdate
from invana.core.auth.models import User
from invana.core.events import actions
from invana.core.events.models import ActorKind, Event
from invana.core.events.services import current_trace_id, diff_changed_fields, emit_event


def _utcnow() -> datetime:
    return datetime.now(UTC)


# ── Reads ────────────────────────────────────────────────────────────────────


async def list_tasks(
    session: AsyncSession,
    *,
    graph_id: str,
    project_id: str | None = None,
    assignee_id: str | None = None,
    status: list[str] | None = None,
    parent_id: str | None = None,
    include_sub_tasks: bool = True,
) -> list[Task]:
    stmt = select(Task).where(Task.graph_id == graph_id)
    if project_id is not None:
        stmt = stmt.where(Task.project_id == project_id)
    if assignee_id is not None:
        stmt = stmt.where(Task.assignee_id == assignee_id)
    if status:
        stmt = stmt.where(Task.status.in_(status))
    if parent_id is not None:
        stmt = stmt.where(Task.parent_id == parent_id)
    elif not include_sub_tasks:
        stmt = stmt.where(Task.parent_id.is_(None))
    stmt = stmt.order_by(Task.created_at.desc())
    return list((await session.execute(stmt)).scalars().all())


async def get_or_404(session: AsyncSession, *, task_id: str, graph_id: str) -> Task:
    task = await session.get(Task, task_id)
    if task is None or task.graph_id != graph_id:
        raise HTTPException(status_code=HTTPStatus.NOT_FOUND, detail="Task not found.")
    return task


async def dependencies_of(session: AsyncSession, task_id: str) -> list[str]:
    stmt = select(TaskDependency.depends_on_id).where(TaskDependency.task_id == task_id)
    return list((await session.execute(stmt)).scalars().all())


async def dependants_of(session: AsyncSession, task_id: str) -> list[str]:
    stmt = select(TaskDependency.task_id).where(TaskDependency.depends_on_id == task_id)
    return list((await session.execute(stmt)).scalars().all())


# ── Writes ───────────────────────────────────────────────────────────────────


async def create_task(session: AsyncSession, *, graph: Graph, payload: TaskCreate, actor: User) -> Task:
    project = None
    if payload.project_key:
        project = await project_services.get_or_404(session, key=payload.project_key, graph_id=graph.id)
        project_services.require_writable(project)

    if payload.parent_id:
        parent = await get_or_404(session, task_id=payload.parent_id, graph_id=graph.id)
        if await _depth(session, parent) >= MAX_TASK_DEPTH - 1:
            raise HTTPException(
                status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
                detail=f"Sub-tasks go {MAX_TASK_DEPTH} deep; past that it is a project.",
            )
        # A sub-task inherits its parent's project unless told otherwise, so a
        # child never silently falls out of the folder its parent is in.
        if project is None and parent.project_id:
            project = await session.get(Project, parent.project_id)

    task = Task(
        graph_id=graph.id,
        project_id=project.id if project else None,
        parent_id=payload.parent_id,
        title=payload.title,
        body=payload.body,
        acceptance=payload.acceptance,
        due_at=payload.due_at,
        created_by_kind="user",
        created_by_id=actor.id,
    )
    session.add(task)
    await session.flush()
    create_event = await emit_event(
        session,
        action=actions.TASK_CREATE,
        target_kind=actions.TARGET_TASK,
        target_id=task.id,
        graph_id=graph.id,
        project_id=task.project_id,
        task_id=task.id,
        actor_id=actor.id,
        details={"title": task.title},
        trace_id=current_trace_id(),
    )
    if payload.assignee_kind and payload.assignee_id:
        await assign(
            session,
            graph=graph,
            task=task,
            assignee_kind=payload.assignee_kind,
            assignee_id=payload.assignee_id,
            actor=actor,
            parent_event_id=create_event.id,
        )
    return task


async def update_task(session: AsyncSession, *, graph: Graph, task: Task, payload: TaskUpdate, actor: User) -> Task:
    await _require_writable(session, task)

    if payload.project_key is not None:
        project = await project_services.get_or_404(session, key=payload.project_key, graph_id=graph.id)
        task.project_id = project.id

    fields = ["title", "body", "acceptance", "due_at"]
    before = {f: getattr(task, f) for f in fields}
    for field in fields:
        value = getattr(payload, field)
        if value is not None:
            setattr(task, field, value)
    changed = diff_changed_fields(before, {f: getattr(task, f) for f in fields}, fields=fields)
    if changed:
        await emit_event(
            session,
            action=actions.TASK_UPDATE,
            target_kind=actions.TARGET_TASK,
            target_id=task.id,
            graph_id=graph.id,
            project_id=task.project_id,
            task_id=task.id,
            actor_id=actor.id,
            details={"changed": changed},
            trace_id=current_trace_id(),
        )

    if payload.assignee_kind == "none":
        await unassign(session, graph=graph, task=task, actor=actor)
    elif payload.assignee_kind and payload.assignee_id:
        await assign(
            session,
            graph=graph,
            task=task,
            assignee_kind=payload.assignee_kind,
            assignee_id=payload.assignee_id,
            actor=actor,
        )
    return task


async def assign(
    session: AsyncSession,
    *,
    graph: Graph,
    task: Task,
    assignee_kind: str,
    assignee_id: str,
    actor: User,
    parent_event_id: str | None = None,
) -> Task:
    """Hand the task to a person or an agent.

    For an agent this is the whole trigger: the assignment opens exactly one
    thinking, and the thinking is what moves the task to ``in_progress``. A
    *blocked* task is the one exception — the agent does nothing and holds no
    budget until the last dependency closes (docs/for-developers/modules/work/spec.mda).
    """
    await _require_writable(session, task)
    agent: Agent | None = None
    if assignee_kind == "agent":
        agent = await agent_services.get_or_404(session, agent_id=assignee_id, graph_id=graph.id)
        if not agent.effective_policy.get("can_be_assigned", True):
            raise HTTPException(
                status_code=HTTPStatus.CONFLICT,
                detail=f"'{agent.name}' does not take assignments.",
            )
    else:
        member = (
            await session.execute(
                select(GraphMember).where(GraphMember.graph_id == graph.id, GraphMember.user_id == assignee_id)
            )
        ).scalar_one_or_none()
        if member is None:
            raise HTTPException(status_code=HTTPStatus.NOT_FOUND, detail="That person is not a member of this graph.")

    task.assignee_kind = assignee_kind
    task.assignee_id = assignee_id
    blockers = await _open_dependencies(session, task)
    task.status = TaskStatus.blocked.value if blockers else TaskStatus.assigned.value
    task.blocked_reason = _blocked_by_text(blockers) if blockers else None

    assign_event = await emit_event(
        session,
        action=actions.TASK_ASSIGN,
        target_kind=actions.TARGET_TASK,
        target_id=task.id,
        graph_id=graph.id,
        project_id=task.project_id,
        task_id=task.id,
        actor_id=actor.id,
        parent_event_id=parent_event_id,
        details={
            "assignee_kind": assignee_kind,
            "assignee_id": assignee_id,
            "assignee_name": agent.name if agent else None,
        },
        trace_id=current_trace_id(),
    )

    if agent is not None and not blockers:
        await start_agent_work(session, graph=graph, task=task, agent=agent, on_behalf_of=actor.id, cause=assign_event)
    return task


async def unassign(session: AsyncSession, *, graph: Graph, task: Task, actor: User) -> Task:
    await _require_writable(session, task)
    previous = task.assignee_id
    task.assignee_kind = None
    task.assignee_id = None
    task.status = TaskStatus.open.value
    task.blocked_reason = None
    await emit_event(
        session,
        action=actions.TASK_UNASSIGN,
        target_kind=actions.TARGET_TASK,
        target_id=task.id,
        graph_id=graph.id,
        project_id=task.project_id,
        task_id=task.id,
        actor_id=actor.id,
        details={"was": previous},
        trace_id=current_trace_id(),
    )
    return task


async def start_agent_work(
    session: AsyncSession,
    *,
    graph: Graph,
    task: Task,
    agent: Agent,
    on_behalf_of: str,
    cause: Event | None = None,
) -> None:
    """Open the one thinking an assignment opens.

    Deferred import: ``thinking.services`` reaches back into tasks to settle a
    result, and the cycle is real rather than accidental — the two halves of
    "a task is worked through as thoughts".
    """
    from invana.thinking.services import open_task_thinking

    if not agent.is_available:
        task.status = TaskStatus.blocked.value
        task.blocked_reason = f"'{agent.name}' is {agent.status}"
        return

    thinking = await open_task_thinking(session, graph=graph, task=task, agent=agent, on_behalf_of_user_id=on_behalf_of)
    task.status = TaskStatus.in_progress.value
    task.blocked_reason = None
    await emit_event(
        session,
        action=actions.TASK_START,
        target_kind=actions.TARGET_TASK,
        target_id=task.id,
        graph_id=graph.id,
        project_id=task.project_id,
        task_id=task.id,
        thinking_id=thinking.id,
        actor_kind=ActorKind.agent,
        actor_id=agent.id,
        on_behalf_of_user_id=on_behalf_of,
        parent_event_id=cause.id if cause else None,
        details={"actor_name": agent.name, "thinking_id": thinking.id},
        trace_id=current_trace_id(),
    )


async def post_result(
    session: AsyncSession,
    *,
    graph: Graph,
    task: Task,
    payload: TaskResultRequest,
    actor_kind: ActorKind,
    actor_id: str | None,
    actor_name: str | None = None,
    on_behalf_of_user_id: str | None = None,
    thinking_id: str | None = None,
) -> Task:
    """The assignee's final statement → ``review``.

    A parent task cannot post a result while a sub-task is open: "done" would
    be a claim about work that has not happened.
    """
    open_children = await _open_children(session, task)
    if open_children:
        raise HTTPException(
            status_code=HTTPStatus.CONFLICT,
            detail=f"{len(open_children)} sub-task(s) are still open.",
        )
    task.result = {
        "summary": payload.summary,
        "thinking_ids": payload.thinking_ids,
        "emitted": payload.emitted,
    }
    task.status = TaskStatus.review.value
    await emit_event(
        session,
        action=actions.TASK_RESULT,
        target_kind=actions.TARGET_TASK,
        target_id=task.id,
        graph_id=graph.id,
        project_id=task.project_id,
        task_id=task.id,
        thinking_id=thinking_id,
        actor_kind=actor_kind,
        actor_id=actor_id,
        on_behalf_of_user_id=on_behalf_of_user_id,
        details={"summary": payload.summary[:500], "actor_name": actor_name},
        trace_id=current_trace_id(),
    )
    return task


async def accept(session: AsyncSession, *, graph: Graph, task: Task, actor: User) -> Task:
    """Only a ``user`` principal reaches this function.

    That is not a check inside it — it is the shape of the call site: the route
    depends on ``get_current_user``, and no agent-side code path calls it. An
    agent accepting its own work would make ``review`` decorative.
    """
    if task.status != TaskStatus.review.value:
        raise HTTPException(
            status_code=HTTPStatus.CONFLICT,
            detail=f"Only a task in review can be accepted; this one is {task.status}.",
        )
    task.status = TaskStatus.done.value
    task.closed_at = _utcnow()
    accept_event = await emit_event(
        session,
        action=actions.TASK_ACCEPT,
        target_kind=actions.TARGET_TASK,
        target_id=task.id,
        graph_id=graph.id,
        project_id=task.project_id,
        task_id=task.id,
        actor_id=actor.id,
        details={"title": task.title},
        trace_id=current_trace_id(),
    )
    await agent_services.retire_ephemeral_for_task(session, task_id=task.id, graph_id=graph.id)
    await unblock_dependants(session, graph=graph, task=task, cause=accept_event)
    return task


async def reject(session: AsyncSession, *, graph: Graph, task: Task, note: str, actor: User) -> Task:
    """A rejection is not a status — it is **a new Thought on the same task**,
    so the timeline shows every round rather than the last one."""
    if task.status != TaskStatus.review.value:
        raise HTTPException(
            status_code=HTTPStatus.CONFLICT,
            detail=f"Only a task in review can be rejected; this one is {task.status}.",
        )
    reject_event = await emit_event(
        session,
        action=actions.TASK_REJECT,
        target_kind=actions.TARGET_TASK,
        target_id=task.id,
        graph_id=graph.id,
        project_id=task.project_id,
        task_id=task.id,
        actor_id=actor.id,
        details={"note": note[:1000]},
        trace_id=current_trace_id(),
    )
    task.status = TaskStatus.assigned.value
    task.result = None
    if task.assignee_kind == "agent" and task.assignee_id:
        agent = await session.get(Agent, task.assignee_id)
        if agent is not None:
            from invana.thinking.services import open_task_thinking

            thinking = await open_task_thinking(
                session,
                graph=graph,
                task=task,
                agent=agent,
                on_behalf_of_user_id=actor.id,
                body=f"{task.body}\n\nRework requested: {note}".strip(),
            )
            task.status = TaskStatus.in_progress.value
            await emit_event(
                session,
                action=actions.TASK_START,
                target_kind=actions.TARGET_TASK,
                target_id=task.id,
                graph_id=graph.id,
                project_id=task.project_id,
                task_id=task.id,
                thinking_id=thinking.id,
                actor_kind=ActorKind.agent,
                actor_id=agent.id,
                on_behalf_of_user_id=actor.id,
                parent_event_id=reject_event.id,
                details={"actor_name": agent.name, "rework": True},
                trace_id=current_trace_id(),
            )
    return task


async def cancel(session: AsyncSession, *, graph: Graph, task: Task, actor: User) -> Task:
    task.status = TaskStatus.cancelled.value
    task.closed_at = _utcnow()
    await emit_event(
        session,
        action=actions.TASK_CANCEL,
        target_kind=actions.TARGET_TASK,
        target_id=task.id,
        graph_id=graph.id,
        project_id=task.project_id,
        task_id=task.id,
        actor_id=actor.id,
        details={"title": task.title},
        trace_id=current_trace_id(),
    )
    await agent_services.retire_ephemeral_for_task(session, task_id=task.id, graph_id=graph.id)
    return task


# ── Dependencies ─────────────────────────────────────────────────────────────


async def add_dependency(
    session: AsyncSession, *, graph: Graph, task: Task, payload: DependencyCreate, actor: User
) -> TaskDependency:
    if payload.depends_on_id == task.id:
        raise HTTPException(status_code=HTTPStatus.UNPROCESSABLE_ENTITY, detail="A task cannot wait on itself.")
    other = await get_or_404(session, task_id=payload.depends_on_id, graph_id=graph.id)

    existing = (
        await session.execute(
            select(TaskDependency).where(TaskDependency.task_id == task.id, TaskDependency.depends_on_id == other.id)
        )
    ).scalar_one_or_none()
    if existing is not None:
        return existing

    edges = await _all_edges(session, graph_id=graph.id)
    edges.append((other.id, task.id))
    try:
        assert_acyclic(edges)
    except DependencyCycle as cycle:
        titles = await _titles(session, cycle.loop)
        raise HTTPException(
            status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
            detail=f"That would close a loop: {' → '.join(titles)}.",
        ) from cycle

    row = TaskDependency(
        task_id=task.id,
        depends_on_id=other.id,
        created_by_kind="user",
        created_by_id=actor.id,
    )
    session.add(row)
    await session.flush()

    if other.status != TaskStatus.done.value and task.status in {
        TaskStatus.assigned.value,
        TaskStatus.open.value,
    }:
        task.status = TaskStatus.blocked.value
        task.blocked_reason = _blocked_by_text([other])

    await emit_event(
        session,
        action=actions.TASK_DEPEND,
        target_kind=actions.TARGET_TASK,
        target_id=task.id,
        graph_id=graph.id,
        project_id=task.project_id,
        task_id=task.id,
        actor_id=actor.id,
        details={"depends_on_id": other.id, "depends_on_title": other.title},
        trace_id=current_trace_id(),
    )
    return row


async def remove_dependency(
    session: AsyncSession, *, graph: Graph, task: Task, depends_on_id: str, actor: User
) -> None:
    row = (
        await session.execute(
            select(TaskDependency).where(
                TaskDependency.task_id == task.id, TaskDependency.depends_on_id == depends_on_id
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=HTTPStatus.NOT_FOUND, detail="Dependency not found.")
    await session.delete(row)
    await session.flush()
    if task.status == TaskStatus.blocked.value:
        remaining = await _open_dependencies(session, task)
        if not remaining:
            task.status = TaskStatus.assigned.value if task.assignee_id else TaskStatus.open.value
            task.blocked_reason = None
        else:
            task.blocked_reason = _blocked_by_text(remaining)
    await emit_event(
        session,
        action=actions.TASK_UNDEPEND,
        target_kind=actions.TARGET_TASK,
        target_id=task.id,
        graph_id=graph.id,
        project_id=task.project_id,
        task_id=task.id,
        actor_id=actor.id,
        details={"depends_on_id": depends_on_id},
        trace_id=current_trace_id(),
    )


async def unblock_dependants(session: AsyncSession, *, graph: Graph, task: Task, cause: Event | None) -> None:
    """The completing task releases whatever was waiting on it.

    The unblock is recorded as a ``task.update`` whose ``parent_event_id``
    points at the acceptance — so the trace answers *why* a task started, not
    just that it did. For an agent assignee, the same trigger that a manual
    assignment uses fires here, which is why the two read identically.
    """
    for dependant_id in await dependants_of(session, task.id):
        dependant = await session.get(Task, dependant_id)
        if dependant is None or dependant.status != TaskStatus.blocked.value:
            continue
        remaining = await _open_dependencies(session, dependant)
        if remaining:
            dependant.blocked_reason = _blocked_by_text(remaining)
            continue

        dependant.status = TaskStatus.assigned.value if dependant.assignee_id else TaskStatus.open.value
        dependant.blocked_reason = None
        await emit_event(
            session,
            action=actions.TASK_UPDATE,
            target_kind=actions.TARGET_TASK,
            target_id=dependant.id,
            graph_id=graph.id,
            project_id=dependant.project_id,
            task_id=dependant.id,
            actor_kind=ActorKind.system,
            parent_event_id=cause.id if cause else None,
            details={
                "status": {"before": TaskStatus.blocked.value, "after": dependant.status},
                "cause": f"task.done {task.id}",
            },
            trace_id=current_trace_id(),
        )
        if dependant.assignee_kind == "agent" and dependant.assignee_id:
            agent = await session.get(Agent, dependant.assignee_id)
            on_behalf = cause.actor_id if cause and cause.actor_kind == ActorKind.user else None
            if agent is not None and on_behalf:
                await start_agent_work(
                    session, graph=graph, task=dependant, agent=agent, on_behalf_of=on_behalf, cause=cause
                )


async def reopen_dependants(session: AsyncSession, *, task: Task) -> None:
    """A rejected dependency pushes back only the dependants that have **not
    started** (docs/for-developers/modules/work/spec.mda). Ones already running keep going and show
    *dependency re-opened* — stopping live work because an upstream review
    turned would waste more than it protects."""
    for dependant_id in await dependants_of(session, task.id):
        dependant = await session.get(Task, dependant_id)
        if dependant is None:
            continue
        if dependant.status in {TaskStatus.open.value, TaskStatus.assigned.value}:
            dependant.status = TaskStatus.blocked.value
            dependant.blocked_reason = _blocked_by_text([task])
        elif dependant.status == TaskStatus.in_progress.value:
            dependant.blocked_reason = f"dependency re-opened: {task.title}"


# ── Helpers ──────────────────────────────────────────────────────────────────


async def _require_writable(session: AsyncSession, task: Task) -> None:
    if task.project_id:
        project = await session.get(Project, task.project_id)
        project_services.require_writable(project)


async def _depth(session: AsyncSession, task: Task) -> int:
    depth = 0
    node = task
    while node.parent_id and depth < MAX_TASK_DEPTH + 1:
        parent = await session.get(Task, node.parent_id)
        if parent is None:
            break
        node = parent
        depth += 1
    return depth


async def _open_children(session: AsyncSession, task: Task) -> list[Task]:
    stmt = select(Task).where(Task.parent_id == task.id, Task.status.in_([s.value for s in OPEN_TASK_STATUSES]))
    return list((await session.execute(stmt)).scalars().all())


async def _open_dependencies(session: AsyncSession, task: Task) -> list[Task]:
    ids = await dependencies_of(session, task.id)
    if not ids:
        return []
    stmt = select(Task).where(Task.id.in_(ids), Task.status != TaskStatus.done.value)
    return list((await session.execute(stmt)).scalars().all())


def _blocked_by_text(blockers: list[Task]) -> str:
    names = ", ".join(t.title for t in blockers[:3])
    extra = f" +{len(blockers) - 3} more" if len(blockers) > 3 else ""
    return f"waits on {names}{extra}"[:255]


async def _all_edges(session: AsyncSession, *, graph_id: str) -> list[tuple[str, str]]:
    """Every dependency edge in the graph, not just the project's — a
    cross-project dependency is allowed, so a cycle can cross one too."""
    stmt = (
        select(TaskDependency.depends_on_id, TaskDependency.task_id)
        .join(Task, Task.id == TaskDependency.task_id)
        .where(Task.graph_id == graph_id)
    )
    return [(a, b) for a, b in (await session.execute(stmt)).all()]


async def _titles(session: AsyncSession, ids: list[str]) -> list[str]:
    if not ids:
        return []
    rows = dict((await session.execute(select(Task.id, Task.title).where(Task.id.in_(ids)))).all())
    return [rows.get(i, i) for i in ids]
