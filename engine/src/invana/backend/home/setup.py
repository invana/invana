"""Setup: how far a Graph is along its four first steps, read from what exists.

Nothing is stored or ticked by hand, so a step whose fact is gone reads as not
done again. ``setup_for`` answers for one Graph; ``me_setup`` for the Graph the
caller is in, or the newest one they may use, or none::

    out = await setup_for(session, graph)
    out.done, out.total          # 2, 4
    out.steps[0]                 # SetupStep(key="connect", done=True, at=datetime(...))
"""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.access.identity.models import Principal
from invana.backend.boards.models import Board
from invana.backend.graphs.graphs import Graph
from invana.backend.home.places import UserPlace
from invana.backend.ontology.models.base import Model, ModelVersion, NodeType
from invana.backend.ontology.scope.access import usable_world_ids

KEYS = ("connect", "model", "publish", "board")


class SetupStep(BaseModel):
    """One step and whether its fact holds."""

    key: Literal["connect", "model", "publish", "board"]
    done: bool
    at: datetime | None  # when the fact first held; null until done


class SetupOut(BaseModel):
    """A Graph's four steps."""

    graph: str | None  # null when the caller has no Graph
    done: int
    total: int
    steps: list[SetupStep]


def _out(graph: str | None, times: dict[str, datetime | None]) -> SetupOut:
    steps = [SetupStep(key=key, done=times.get(key) is not None, at=times.get(key)) for key in KEYS]  # type: ignore[arg-type]
    return SetupOut(graph=graph, done=sum(s.done for s in steps), total=len(steps), steps=steps)


async def setup_for(session: AsyncSession, graph: Graph) -> SetupOut:
    """The four steps of ``graph``."""
    has_type = (
        select(func.min(ModelVersion.created_at))
        .join(Model, Model.id == ModelVersion.model_id)
        .join(NodeType, NodeType.version_id == ModelVersion.id)
        .where(Model.graph_id == graph.id)
    )
    published = (
        select(func.min(ModelVersion.published_at))
        .join(Model, Model.id == ModelVersion.model_id)
        .where(Model.graph_id == graph.id)
    )
    first_board = select(func.min(Board.created_at)).where(Board.graph_id == graph.id)
    return _out(
        graph.name,
        {
            "connect": graph.created_at,
            "model": await session.scalar(has_type),
            "publish": await session.scalar(published),
            "board": await session.scalar(first_board),
        },
    )


async def me_setup(session: AsyncSession, principal: Principal) -> SetupOut:
    """The steps of the caller's Graph: where they were last, else the newest they may use, else none."""
    last: list[uuid.UUID] = list(
        await session.scalars(
            select(UserPlace.graph_id)
            .where(UserPlace.user_id == principal.user_id)
            .order_by(UserPlace.visited_at.desc())
        )
    )
    newest = list(await session.scalars(select(Graph.id).order_by(Graph.created_at.desc())))
    for graph_id in [*last, *newest]:
        graph = await session.get(Graph, graph_id)
        if graph is None:
            continue
        usable = await usable_world_ids(session, graph, principal)
        if usable is None or usable:
            return await setup_for(session, graph)
    return _out(None, {})
