"""Setup: how far a Graph is along its four first steps, read from what exists.

Nothing is stored or ticked by hand, so a step whose fact is gone reads as not
done again. ``setup_for`` answers for one Graph; ``me_setup`` for the Graph the
caller is in, or the newest one they may use, or none::

    out = await setup_for(session, graph)
    out.done, out.total          # 2, 4
    out.steps[0].detail          # "Connection db · 12 nodes read"
"""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.access.identity.models import Principal
from invana.backend.boards.models import Board
from invana.backend.connectors.connections import Connection
from invana.backend.connectors.stats import Stats
from invana.backend.graphs.graphs import Graph
from invana.backend.home.places import UserPlace
from invana.backend.ontology.models.base import Model, ModelVersion, NodeType

KEYS = ("connect", "model", "publish", "board")


class SetupStep(BaseModel):
    """One step and whether its fact holds."""

    key: Literal["connect", "model", "publish", "board"]
    done: bool
    at: datetime | None  # when the fact first held; null until done
    detail: str | None  # what made it done, from what the engine holds; null when there is nothing to say


class SetupOut(BaseModel):
    """A Graph's four steps."""

    graph: str | None  # null when the caller has no Graph
    done: int
    total: int
    steps: list[SetupStep]


def _out(graph: str | None, facts: dict[str, tuple[datetime, str | None]]) -> SetupOut:
    steps = [
        SetupStep(
            key=key,  # type: ignore[arg-type]
            done=key in facts,
            at=facts[key][0] if key in facts else None,
            detail=facts[key][1] if key in facts else None,
        )
        for key in KEYS
    ]
    return SetupOut(graph=graph, done=sum(s.done for s in steps), total=len(steps), steps=steps)


def _plural(count: int, word: str) -> str:
    return f"{count:,} {word}" if count == 1 else f"{count:,} {word}s"


async def _connect(session: AsyncSession, graph: Graph) -> str | None:
    """ "Connection *name* · *n* nodes read" from the last stats snapshot; "Connection *name*" until it is read."""
    connection = await session.get(Connection, graph.connection_id)
    if connection is None:
        return None
    said = f"Connection {connection.name}"
    if connection.last_stats is None:
        return said
    nodes = next((f.value for f in Stats.model_validate(connection.last_stats).figures if f.key == "nodes"), None)
    return said if not isinstance(nodes, int | float) else f"{said} · {_plural(int(nodes), 'node')} read"


async def _model(session: AsyncSession, graph: Graph) -> tuple[datetime, str] | None:
    """The first version with a node type: when it was made, and "*model* · v*n* …" naming it."""
    row = (
        await session.execute(
            select(ModelVersion, Model)
            .join(Model, Model.id == ModelVersion.model_id)
            .where(
                Model.graph_id == graph.id,
                select(NodeType.id).where(NodeType.version_id == ModelVersion.id).exists(),
            )
            .order_by(ModelVersion.created_at)
            .limit(1)
        )
    ).first()
    if row is None:
        return None
    version, model = row
    if version.drafted is not None:
        read = len(version.drafted.get("node_types", []))
        return version.created_at, f"{model.name} · v{version.number} draft · {_plural(read, 'type')} read"
    types = await session.scalar(select(func.count()).select_from(NodeType).where(NodeType.version_id == version.id))
    return version.created_at, f"{model.name} · v{version.number} · {_plural(types or 0, 'type')}"


async def _publish(session: AsyncSession, graph: Graph) -> tuple[datetime, str] | None:
    """The first published version: when, and "*model* v*n* published"."""
    row = (
        await session.execute(
            select(ModelVersion, Model)
            .join(Model, Model.id == ModelVersion.model_id)
            .where(Model.graph_id == graph.id, ModelVersion.published_at.is_not(None))
            .order_by(ModelVersion.published_at)
            .limit(1)
        )
    ).first()
    if row is None or row[0].published_at is None:
        return None
    return row[0].published_at, f"{row[1].name} v{row[0].number} published"


async def setup_for(session: AsyncSession, graph: Graph) -> SetupOut:
    """The four steps of ``graph``, each done one saying what made it so."""
    facts: dict[str, tuple[datetime, str | None]] = {"connect": (graph.created_at, await _connect(session, graph))}
    if model := await _model(session, graph):
        facts["model"] = model
    if published := await _publish(session, graph):
        facts["publish"] = published
    board = (
        await session.execute(
            select(Board.created_at, Board.title).where(Board.graph_id == graph.id).order_by(Board.created_at).limit(1)
        )
    ).first()
    if board is not None:
        facts["board"] = (board[0], board[1])
    return _out(graph.name, facts)


async def me_setup(session: AsyncSession, principal: Principal) -> SetupOut:
    """The steps of the caller's Graph: where they were last, else their newest, else none."""
    last: list[uuid.UUID] = list(
        await session.scalars(
            select(UserPlace.graph_id)
            .where(UserPlace.user_id == principal.user_id)
            .order_by(UserPlace.visited_at.desc())
        )
    )
    newest = list(
        await session.scalars(
            select(Graph.id).where(Graph.owner_id == principal.user_id).order_by(Graph.created_at.desc())
        )
    )
    for graph_id in [*last, *newest]:
        graph = await session.get(Graph, graph_id)
        if graph is None or graph.owner_id != principal.user_id:
            continue
        return await setup_for(session, graph)
    return _out(None, {})
