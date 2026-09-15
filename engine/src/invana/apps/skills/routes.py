"""HTTP routes for graph-scoped Skills (MVP § 2.4).

Endpoints (all under ``/api/v1/u/{username}/{graphSlug}/skills``)
----------------------------------------------------------------
GET    /         list
POST   /         create
GET    /{id}     detail
PATCH  /{id}     update
DELETE /{id}     hard delete
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Path, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from invana.apps.agents.schemas import AgentRead, SkillUsageResponse, SkillUsageStep
from invana.apps.agents.store import AgentStore
from invana.apps.graphs.deps import (
    require_graph_member,
    resolve_graph_by_username_slug,
)
from invana.apps.graphs.models import Graph, GraphMember
from invana.apps.skills import services
from invana.apps.skills.schemas import (
    SkillCreate,
    SkillListResponse,
    SkillRead,
    SkillUpdate,
)
from invana.core.auth.deps import get_current_user
from invana.core.auth.models import User
from invana.core.db import get_session

skills_router = APIRouter(
    prefix="/api/v1/u/{username}/{graphSlug}/skills",
    tags=["skills"],
)


@skills_router.get("", response_model=SkillListResponse)
async def list_skills(
    _: GraphMember = Depends(require_graph_member),
    graph: Graph = Depends(resolve_graph_by_username_slug),
    session: AsyncSession = Depends(get_session),
) -> SkillListResponse:
    items = await services.list_skills(session, graph_id=graph.id)
    reads = [SkillRead.model_validate(s) for s in items]
    return SkillListResponse(items=reads, total=len(reads))


@skills_router.post("", response_model=SkillRead, status_code=status.HTTP_201_CREATED)
async def create_skill(
    payload: SkillCreate,
    _: GraphMember = Depends(require_graph_member),
    graph: Graph = Depends(resolve_graph_by_username_slug),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> SkillRead:
    skill = await services.create_skill(session, graph_id=graph.id, payload=payload, actor_id=user.id)
    await session.commit()
    await session.refresh(skill)
    return SkillRead.model_validate(skill)


@skills_router.get("/{skill_id}", response_model=SkillRead)
async def get_skill(
    skill_id: str = Path(...),
    _: GraphMember = Depends(require_graph_member),
    graph: Graph = Depends(resolve_graph_by_username_slug),
    session: AsyncSession = Depends(get_session),
) -> SkillRead:
    skill = await services.get_or_404(session, skill_id=skill_id, graph_id=graph.id)
    return SkillRead.model_validate(skill)


@skills_router.patch("/{skill_id}", response_model=SkillRead)
async def update_skill(
    payload: SkillUpdate,
    skill_id: str = Path(...),
    _: GraphMember = Depends(require_graph_member),
    graph: Graph = Depends(resolve_graph_by_username_slug),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> SkillRead:
    skill = await services.get_or_404(session, skill_id=skill_id, graph_id=graph.id)
    updated = await services.update_skill(session, skill=skill, payload=payload, actor_id=user.id)
    await session.commit()
    await session.refresh(updated)
    return SkillRead.model_validate(updated)


@skills_router.delete("/{skill_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_skill(
    skill_id: str = Path(...),
    _: GraphMember = Depends(require_graph_member),
    graph: Graph = Depends(resolve_graph_by_username_slug),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> Response:
    skill = await services.get_or_404(session, skill_id=skill_id, graph_id=graph.id)
    await services.delete_skill(session, skill=skill, actor_id=user.id)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@skills_router.get("/{skill_id}/usage", response_model=SkillUsageResponse)
async def skill_usage(
    skill_id: str = Path(...),
    limit: int = 25,
    _: GraphMember = Depends(require_graph_member),
    graph: Graph = Depends(resolve_graph_by_username_slug),
    session: AsyncSession = Depends(get_session),
) -> SkillUsageResponse:
    """Where this skill is carried, and where it was offered or reported.

    Two levels, labelled honestly (docs/for-developers/modules/work/spec.md): *offered* is a fact written
    by prompt assembly; *reported* is the model saying it followed the prose.
    ``reported`` on a row is the difference, and the badge says so.
    """
    from sqlalchemy import select

    from invana.thinking.models import Thinking, ThinkingStep

    skill = await services.get_or_404(session, skill_id=skill_id, graph_id=graph.id)
    agents = await AgentStore().bound_to_skill(session, graph_id=graph.id, skill_id=skill.id)

    rows = list(
        (
            await session.execute(
                select(ThinkingStep)
                .join(Thinking, Thinking.id == ThinkingStep.thinking_id)
                .where(Thinking.graph_id == graph.id)
                .order_by(ThinkingStep.finished_at.desc().nullslast())
                .limit(400)
            )
        )
        .scalars()
        .all()
    )
    steps = [
        SkillUsageStep(
            thinking_id=row.thinking_id,
            step_id=row.id,
            label=row.label,
            task_key=row.task_key,
            reported=skill.id in (row.skills_applied or []),
            finished_at=row.finished_at,
        )
        for row in rows
        if skill.id in (row.skills_offered or [])
    ][:limit]

    return SkillUsageResponse(
        skill_id=skill.id,
        used_by=[AgentRead.model_validate(a) for a in agents],
        recent_steps=steps,
    )
