"""A node type's icon.

The icon is the type's look, not its schema: it is kept by the type's lineage ``key``, outside the model's versions,
so it carries across versions and renames, needs no draft and changes no version. A type deleted from the draft keeps
its icon until the model is deleted, so restoring the type brings it back. Edge types have none.

A type with no icon draws the hexagon. The hexagon is therefore not in the set: clearing the icon is the one way back
to it. Every other name is refused with ``type.icon_unknown``.
"""

import uuid
from datetime import datetime

from sqlalchemy import ForeignKey, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from invana.backend.core.db import Base, utcnow
from invana.backend.core.errors import NotFound
from invana.backend.ontology.errors import TypeIconUnknown
from invana.backend.ontology.models.base import Model, ModelVersion, NodeType, VersionState

TYPE_ICONS = frozenset(
    {
        "plane",
        "route",
        "map-pin",
        "globe",
        "flag",
        "building",
        "building-2",
        "landmark",
        "house",
        "store",
        "factory",
        "warehouse",
        "user",
        "users",
        "briefcase",
        "newspaper",
        "megaphone",
        "message-square",
        "mail",
        "phone",
        "hash",
        "tag",
        "file-text",
        "book",
        "calendar",
        "handshake",
        "badge-dollar-sign",
        "wallet",
        "credit-card",
        "shopping-cart",
        "package",
        "truck",
        "ship",
        "database",
        "server",
        "network",
        "shield",
        "heart-pulse",
        "graduation-cap",
        "cpu",
        "key",
    }
)
"""The icons a node type may wear: kit (lucide) icon names."""


class TypeIcon(Base):
    """The icon one node type wears, by its lineage key."""

    __tablename__ = "ontology_type_icons"

    model_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ontology_models.id", ondelete="CASCADE"), primary_key=True)
    type_key: Mapped[uuid.UUID] = mapped_column(primary_key=True)  # the node type's lineage key
    icon: Mapped[str]  # a name from TYPE_ICONS
    set_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    set_at: Mapped[datetime] = mapped_column(default=utcnow)


async def model_icons(session: AsyncSession, model_id: uuid.UUID) -> dict[uuid.UUID, str]:
    """Each icon set on a node type of the model, by the type's key."""
    rows = await session.scalars(select(TypeIcon).where(TypeIcon.model_id == model_id))
    return {row.type_key: row.icon for row in rows}


async def node_type_now(session: AsyncSession, model: Model, key: uuid.UUID) -> NodeType:
    """The node type with ``key`` as the model reads it now: in its draft, else its active version.

    Raises ``NotFound`` for a key that is no node type there, an edge type's included.
    """
    rows = await session.execute(
        select(NodeType, ModelVersion.state)
        .join(ModelVersion, NodeType.version_id == ModelVersion.id)
        .where(
            ModelVersion.model_id == model.id,
            ModelVersion.state.in_([VersionState.DRAFT, VersionState.ACTIVE]),
            NodeType.key == key,
        )
    )
    found = {state: node for node, state in rows}
    node = found.get(VersionState.DRAFT) or found.get(VersionState.ACTIVE)
    if node is None:
        raise NotFound(f"{model.name} has no node type with key {key}.")
    return node


async def set_icon(
    session: AsyncSession, model: Model, key: uuid.UUID, icon: str, set_by: uuid.UUID | None
) -> tuple[str | None, str]:
    """Set a node type's icon; answers the icon it had (``None`` for none) and the one it has."""
    if icon not in TYPE_ICONS:
        raise TypeIconUnknown(f"{icon!r} is not a type icon. Pick one of: {', '.join(sorted(TYPE_ICONS))}.")
    await node_type_now(session, model, key)
    row = await session.get(TypeIcon, (model.id, key))
    before = row.icon if row else None
    if row is None:
        session.add(TypeIcon(model_id=model.id, type_key=key, icon=icon, set_by=set_by, set_at=utcnow()))
    else:
        row.icon, row.set_by, row.set_at = icon, set_by, utcnow()
    await session.flush()
    return before, icon


async def clear_icon(session: AsyncSession, model: Model, key: uuid.UUID) -> str | None:
    """Clear a node type's icon, so it draws the hexagon; answers the icon it had (``None`` for none)."""
    await node_type_now(session, model, key)
    row = await session.get(TypeIcon, (model.id, key))
    if row is None:
        return None
    before = row.icon
    await session.delete(row)
    await session.flush()
    return before
