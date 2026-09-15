"""Service layer for Projects and staffing."""

from __future__ import annotations

import re
from http import HTTPStatus

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from invana.apps.agents.models import Agent
from invana.apps.projects.models import Project, ProjectAssignment, ProjectStatus
from invana.apps.projects.schemas import AssignmentCreate, ProjectCreate, ProjectRead, ProjectUpdate
from invana.apps.work.models import OPEN_TASK_STATUSES, Task
from invana.core.auth.models import User
from invana.core.events import actions
from invana.core.events.services import current_trace_id, diff_changed_fields, emit_event

_SLUG_STRIP = re.compile(r"[^a-z0-9]+")


def slugify(name: str) -> str:
    slug = _SLUG_STRIP.sub("-", name.lower()).strip("-")
    return (slug or "project")[:64]


async def list_projects(session: AsyncSession, *, graph_id: str) -> list[ProjectRead]:
    projects = list(
        (
            await session.execute(
                select(Project).where(Project.graph_id == graph_id).order_by(Project.status, Project.name)
            )
        )
        .scalars()
        .all()
    )
    counts = dict(
        (
            await session.execute(
                select(Task.project_id, func.count(Task.id)).where(Task.graph_id == graph_id).group_by(Task.project_id)
            )
        ).all()
    )
    open_counts = dict(
        (
            await session.execute(
                select(Task.project_id, func.count(Task.id))
                .where(Task.graph_id == graph_id, Task.status.in_([s.value for s in OPEN_TASK_STATUSES]))
                .group_by(Task.project_id)
            )
        ).all()
    )
    out: list[ProjectRead] = []
    for project in projects:
        read = ProjectRead.model_validate(project)
        read.task_count = counts.get(project.id, 0)
        read.open_task_count = open_counts.get(project.id, 0)
        out.append(read)
    return out


async def get_or_404(session: AsyncSession, *, key: str, graph_id: str) -> Project:
    project = (
        await session.execute(select(Project).where(Project.graph_id == graph_id, Project.key == key))
    ).scalar_one_or_none()
    if project is None:
        raise HTTPException(status_code=HTTPStatus.NOT_FOUND, detail="Project not found.")
    return project


def require_writable(project: Project | None) -> None:
    """An archived project freezes its tasks read-only (docs/for-developers/modules/work/spec.md).

    Running thinkings finish — freezing is about what a *person or an agent may
    start*, not about killing work already in flight.
    """
    if project is not None and project.status == ProjectStatus.archived.value:
        raise HTTPException(
            status_code=HTTPStatus.CONFLICT,
            detail=f"Project '{project.key}' is archived; its tasks are read-only.",
        )


async def create_project(session: AsyncSession, *, graph_id: str, payload: ProjectCreate, actor: User) -> Project:
    project = Project(
        graph_id=graph_id,
        key=payload.key or slugify(payload.name),
        name=payload.name,
        description=payload.description,
        created_by_kind="user",
        created_by_id=actor.id,
    )
    session.add(project)
    try:
        await session.flush()
    except IntegrityError as exc:
        raise HTTPException(
            status_code=HTTPStatus.CONFLICT,
            detail=f"A project keyed '{project.key}' already exists in this graph.",
        ) from exc
    await emit_event(
        session,
        action=actions.PROJECT_CREATE,
        target_kind=actions.TARGET_PROJECT,
        target_id=project.id,
        graph_id=graph_id,
        project_id=project.id,
        actor_id=actor.id,
        details={"key": project.key, "name": project.name},
        trace_id=current_trace_id(),
    )
    return project


async def update_project(session: AsyncSession, *, project: Project, payload: ProjectUpdate, actor: User) -> Project:
    fields = ["name", "description", "status"]
    before = {f: getattr(project, f) for f in fields}
    for field in fields:
        value = getattr(payload, field)
        if value is not None:
            setattr(project, field, value)
    after = {f: getattr(project, f) for f in fields}
    changed = diff_changed_fields(before, after, fields=fields)
    if changed:
        archiving = changed.get("status", {}).get("after") == ProjectStatus.archived.value
        await emit_event(
            session,
            action=actions.PROJECT_ARCHIVE if archiving else actions.PROJECT_UPDATE,
            target_kind=actions.TARGET_PROJECT,
            target_id=project.id,
            graph_id=project.graph_id,
            project_id=project.id,
            actor_id=actor.id,
            details={"key": project.key, "changed": changed},
            trace_id=current_trace_id(),
        )
    return project


async def delete_project(session: AsyncSession, *, project: Project, actor: User) -> None:
    """Hard delete. Its tasks survive with ``project_id`` NULL — they move to
    the graph's "No project" bucket rather than disappearing with the folder
    someone filed them in."""
    key, graph_id, project_id = project.key, project.graph_id, project.id
    await session.delete(project)
    await emit_event(
        session,
        action=actions.PROJECT_DELETE,
        target_kind=actions.TARGET_PROJECT,
        target_id=project_id,
        graph_id=graph_id,
        actor_id=actor.id,
        details={"key": key},
        trace_id=current_trace_id(),
    )


# ── Staffing ─────────────────────────────────────────────────────────────────


async def list_assignments(session: AsyncSession, *, project: Project) -> list[tuple[ProjectAssignment, str | None]]:
    rows = list(
        (
            await session.execute(
                select(ProjectAssignment)
                .where(ProjectAssignment.project_id == project.id)
                .order_by(ProjectAssignment.assigned_at)
            )
        )
        .scalars()
        .all()
    )
    out: list[tuple[ProjectAssignment, str | None]] = []
    for row in rows:
        name: str | None = None
        if row.principal_kind == "user":
            user = await session.get(User, row.principal_id)
            name = user.username if user else None
        else:
            agent = await session.get(Agent, row.principal_id)
            name = agent.name if agent else None
        out.append((row, name))
    return out


async def staff(
    session: AsyncSession, *, project: Project, payload: AssignmentCreate, actor: User
) -> ProjectAssignment:
    existing = (
        await session.execute(
            select(ProjectAssignment).where(
                ProjectAssignment.project_id == project.id,
                ProjectAssignment.principal_kind == payload.principal_kind,
                ProjectAssignment.principal_id == payload.principal_id,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        return existing

    await _require_principal_in_atlas(
        session, graph_id=project.graph_id, kind=payload.principal_kind, principal_id=payload.principal_id
    )
    row = ProjectAssignment(
        project_id=project.id,
        principal_kind=payload.principal_kind,
        principal_id=payload.principal_id,
        assigned_by_kind="user",
        assigned_by_id=actor.id,
    )
    session.add(row)
    await session.flush()
    await emit_event(
        session,
        action=actions.PROJECT_STAFF,
        target_kind=actions.TARGET_PROJECT,
        target_id=project.id,
        graph_id=project.graph_id,
        project_id=project.id,
        actor_id=actor.id,
        details={"principal_kind": payload.principal_kind, "principal_id": payload.principal_id},
        trace_id=current_trace_id(),
    )
    return row


async def unstaff(session: AsyncSession, *, project: Project, assignment_id: str, actor: User) -> None:
    row = await session.get(ProjectAssignment, assignment_id)
    if row is None or row.project_id != project.id:
        raise HTTPException(status_code=HTTPStatus.NOT_FOUND, detail="Assignment not found.")
    details = {"principal_kind": row.principal_kind, "principal_id": row.principal_id}
    await session.delete(row)
    await emit_event(
        session,
        action=actions.PROJECT_UNSTAFF,
        target_kind=actions.TARGET_PROJECT,
        target_id=project.id,
        graph_id=project.graph_id,
        project_id=project.id,
        actor_id=actor.id,
        details=details,
        trace_id=current_trace_id(),
    )


async def _require_principal_in_atlas(session: AsyncSession, *, graph_id: str, kind: str, principal_id: str) -> None:
    """Staffing is not a permission, but it still cannot name a stranger."""
    from invana.apps.graphs.models import GraphMember

    if kind == "agent":
        agent = await session.get(Agent, principal_id)
        if agent is None or agent.graph_id != graph_id:
            raise HTTPException(status_code=HTTPStatus.NOT_FOUND, detail="Agent not found in this graph.")
        return
    member = (
        await session.execute(
            select(GraphMember).where(GraphMember.graph_id == graph_id, GraphMember.user_id == principal_id)
        )
    ).scalar_one_or_none()
    if member is None:
        raise HTTPException(status_code=HTTPStatus.NOT_FOUND, detail="That person is not a member of this graph.")
