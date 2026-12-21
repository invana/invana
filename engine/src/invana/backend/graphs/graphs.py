"""Graphs: a named scope over one connection, and the models that describe it.

A Graph is what Studio's Model and Explore products open (``airways``). It binds
exactly one connection, and a connection serves at most one Graph. Every
function takes the caller's session and leaves committing to it::

    graph = await create_graph(session, name="airways", connection_id=connection.id)
    graph = await get_graph(session, "airways", owner.id)

The owner is the one seam for who may see a Graph: another user's Graph is as
absent as a missing one.
"""

import re
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import ForeignKey, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from invana.backend.access.record.recorder import fold_graph_usage
from invana.backend.connectors.connections import Connection, get_connection
from invana.backend.connectors.manifest import Category
from invana.backend.connectors.registry import connector_registry
from invana.backend.core.db import Base, HasId, HasTimestamps
from invana.backend.core.errors import Conflict, NotFound, ValidationFailed

NAME_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{1,62}$")


class Graph(HasId, HasTimestamps, Base):
    """A named scope over one connection."""

    __tablename__ = "graphs"

    name: Mapped[str] = mapped_column(unique=True)  # lowercase; in every URL
    owner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))  # who may see and use it
    connection_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("connections.id", ondelete="CASCADE"), unique=True)
    description: Mapped[str] = mapped_column(default="")
    drift: Mapped[int | None]  # findings at the last drift check; null before the first
    drift_checked_at: Mapped[datetime | None]
    undeclared: Mapped[list[dict[str, Any]] | None] = mapped_column(
        JSONB(none_as_null=True)
    )  # labels with nodes in no active model, [{label, count}], at the last drift check
    breaking: Mapped[int | None]  # nodes breaking a rule at the last conformance check, summed over the rules
    breaking_checked_at: Mapped[datetime | None]


class NotGraphDatabase(ValidationFailed):
    """A Graph is held by a graph database; the connection chosen is another kind of source."""

    code = "graph.not_graph_database"
    title = "Not a graph database"


def connection_category(connection: Connection) -> Category | None:
    """The category of the connection's connector, or None when the connector is not installed."""
    try:
        return connector_registry.get(connection.kind).manifest.category
    except NotFound:
        return None


def _check_name(name: str) -> str:
    name = name.strip().lower()
    if not NAME_PATTERN.fullmatch(name):
        raise ValidationFailed(
            "A Graph name is 2 to 63 lowercase letters, digits, '_' or '-', starting with a letter or digit."
        )
    return name


async def _flush(session: AsyncSession) -> None:
    try:
        await session.flush()
    except IntegrityError as error:
        raise Conflict("That name is taken, or the connection already serves a Graph.") from error


async def create_graph(
    session: AsyncSession, owner_id: uuid.UUID, *, name: str, connection_id: uuid.UUID, description: str = ""
) -> Graph:
    """Create a Graph over one of the owner's connections."""
    connection = await get_connection(session, connection_id, owner_id)
    if connection_category(connection) is not Category.GRAPH_DATABASE:
        raise NotGraphDatabase(
            f"{connection.name} is a {connection.kind} connection. A Graph is held by a graph database."
        )
    graph = Graph(name=_check_name(name), owner_id=owner_id, connection_id=connection_id, description=description)
    session.add(graph)
    await _flush(session)
    return graph


async def list_graphs(session: AsyncSession, owner_id: uuid.UUID) -> list[Graph]:
    """The owner's Graphs, by name."""
    return list(await session.scalars(select(Graph).where(Graph.owner_id == owner_id).order_by(Graph.name)))


async def get_graph(session: AsyncSession, name: str, owner_id: uuid.UUID) -> Graph:
    """Return the owner's Graph named ``name``, or raise ``NotFound``."""
    graph = await session.scalar(select(Graph).where(Graph.name == name, Graph.owner_id == owner_id))
    if graph is None:
        raise NotFound(f"No Graph named {name!r}.")
    return graph


async def update_graph(
    session: AsyncSession,
    name: str,
    owner_id: uuid.UUID,
    *,
    new_name: str | None = None,
    description: str | None = None,
) -> Graph:
    """Rename a Graph or change its description."""
    graph = await get_graph(session, name, owner_id)
    if new_name is not None:
        graph.name = _check_name(new_name)
    if description is not None:
        graph.description = description
    await _flush(session)
    return graph


async def delete_graph(session: AsyncSession, name: str, owner_id: uuid.UUID) -> Graph:
    """Delete a Graph and, with it, its models; the connection stays."""
    graph = await get_graph(session, name, owner_id)
    await fold_graph_usage(session, graph.id)
    await session.delete(graph)
    return graph


async def graph_connection(session: AsyncSession, graph: Graph) -> Connection:
    """The connection a Graph is over."""
    return await get_connection(session, graph.connection_id, graph.owner_id)
