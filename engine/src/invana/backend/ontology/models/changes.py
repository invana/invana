"""A draft's edits, one row per difference, each naming who made it: ``ontology_draft_changes``.

Every function in ``store`` that edits a draft takes the content before the edit and records the difference in the
edit's own transaction, so a refused edit leaves no row. The rows stay with the version once it is published, and go
with a discarded draft (its ``draft_discarded`` event keeps the changes)::

    before = await version_content(session, draft)
    ...                                                       # the edit
    await record_edits(session, draft, before, await version_content(session, draft), actor)
    await record_import(session, draft, model.name, actor)    # a draft made from a file, a starter or the data

    rows = await version_changes(session, version)            # oldest first, each with its actor's name
"""

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel
from sqlalchemy import Enum, ForeignKey, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from invana.backend.access.identity.models import User
from invana.backend.core.db import Base, HasCreatedAt, HasId
from invana.backend.core.errors import NotFound
from invana.backend.ontology.actors import Caller, CallerKind
from invana.backend.ontology.models.base import Content, EdgeType, Model, ModelVersion, NodeType
from invana.backend.ontology.models.diff import Change, edits


class ChangeOp(StrEnum):
    """What an edit did."""

    ADD = "add"
    CHANGE = "change"
    REMOVE = "remove"
    ADOPT = "adopt"  # an index in the database declared on its property
    IMPORT = "import"  # a whole draft from a file, a starter or the data


class ChangeKind(StrEnum):
    """What an edit was to."""

    NODE_TYPE = "node_type"
    EDGE_TYPE = "edge_type"
    PROPERTY = "property"
    MODEL = "model"


def _enum(kind: type[StrEnum], name: str) -> Enum:
    return Enum(kind, name=name, values_callable=lambda e: [m.value for m in e])


class DraftChange(HasId, HasCreatedAt, Base):
    """One difference an edit made to a draft, and who made it; ids are UUIDv7, so ``id`` is the order of edits."""

    __tablename__ = "ontology_draft_changes"

    version_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("ontology_model_versions.id", ondelete="CASCADE"), index=True
    )
    op: Mapped[ChangeOp] = mapped_column(_enum(ChangeOp, "draft_change_op"))
    kind: Mapped[ChangeKind] = mapped_column(_enum(ChangeKind, "draft_change_kind"))
    target_key: Mapped[uuid.UUID | None]  # the type's lineage key; null for a model
    target: Mapped[str]  # as it reads: airport, airport.opened
    before: Mapped[dict[str, Any] | None] = mapped_column(JSONB)  # the whole shape; null on add
    after: Mapped[dict[str, Any] | None] = mapped_column(JSONB)  # null on remove
    actor_kind: Mapped[CallerKind] = mapped_column(_enum(CallerKind, "draft_change_actor_kind"))
    actor_id: Mapped[uuid.UUID | None]  # a user; for an API key, its owner
    proposal_id: Mapped[uuid.UUID | None]  # the assistant proposal whose accepted step made it


class DraftChangeOut(BaseModel):
    """One edit, with who made it."""

    id: uuid.UUID
    op: ChangeOp
    kind: ChangeKind
    target_key: uuid.UUID | None
    target: str
    before: dict[str, Any] | None
    after: dict[str, Any] | None
    actor_kind: CallerKind
    actor_id: uuid.UUID | None
    actor: str | None  # the user's name; null once the user is gone
    proposal_id: uuid.UUID | None
    created_at: datetime


_OPS = {"added": ChangeOp.ADD, "changed": ChangeOp.CHANGE, "removed": ChangeOp.REMOVE}


def _shape(content: Content, change: Change) -> dict[str, Any] | None:
    """The type or property ``change`` names, as ``content`` holds it; none when it is not there."""
    owner = next((t for t in (*content.node_types, *content.edge_types) if t.key == change.key), None)
    if owner is None or change.target != "property":
        return owner.model_dump(mode="json") if owner else None
    name = change.where.rsplit(".", 1)[1]
    prop = next((p for p in owner.properties if p.name == name), None)
    return prop.model_dump(mode="json") if prop else None


def _row(draft: ModelVersion, actor: Caller, proposal_id: uuid.UUID | None, **fields: Any) -> DraftChange:
    return DraftChange(version_id=draft.id, actor_kind=actor.kind, actor_id=actor.id, proposal_id=proposal_id, **fields)


async def record_edits(
    session: AsyncSession,
    draft: ModelVersion,
    before: Content,
    after: Content,
    actor: Caller,
    *,
    proposal_id: uuid.UUID | None = None,
    op: ChangeOp | None = None,
) -> None:
    """A row for each difference between ``before`` and ``after``; ``op`` names them all, as ``adopt`` does."""
    session.add_all(
        _row(
            draft,
            actor,
            proposal_id,
            op=op or _OPS[c.kind],
            kind=ChangeKind(c.target),
            target_key=c.key,
            target=c.where,
            before=_shape(before, c),
            after=_shape(after, c),
        )
        for c in edits(before, after)
    )
    await session.flush()


async def record_import(
    session: AsyncSession, draft: ModelVersion, model: str, actor: Caller, *, proposal_id: uuid.UUID | None = None
) -> None:
    """One row for a whole draft made from a file, a starter or the data."""
    session.add(_row(draft, actor, proposal_id, op=ChangeOp.IMPORT, kind=ChangeKind.MODEL, target=model))
    await session.flush()


def _out(c: DraftChange, name: str | None) -> DraftChangeOut:
    return DraftChangeOut(
        id=c.id,
        op=c.op,
        kind=c.kind,
        target_key=c.target_key,
        target=c.target,
        before=c.before,
        after=c.after,
        actor_kind=c.actor_kind,
        actor_id=c.actor_id,
        actor=name,
        proposal_id=c.proposal_id,
        created_at=c.created_at,
    )


async def version_changes(session: AsyncSession, version: ModelVersion) -> list[DraftChangeOut]:
    """A version's edits, oldest first, each with its actor's name."""
    rows = await session.execute(
        select(DraftChange, User.username)
        .outerjoin(User, User.id == DraftChange.actor_id)
        .where(DraftChange.version_id == version.id)
        .order_by(DraftChange.id)
    )
    return [_out(c, name) for c, name in rows]


class TypeChangeOut(DraftChangeOut):
    """One edit to a type, with the version it was made in."""

    version: int
    version_state: str  # draft · active · retired
    published_at: datetime | None  # null while the version is a draft


async def type_history(session: AsyncSession, model: Model, key: uuid.UUID) -> list[TypeChangeOut]:
    """Every edit to the type ``key`` across ``model``'s versions, newest first, each with its version.

    By lineage key, so a rename keeps its history; a type no version of the model has is ``NotFound``.
    """
    held = [
        await session.scalar(
            select(ModelVersion.id)
            .join(table, table.version_id == ModelVersion.id)
            .where(ModelVersion.model_id == model.id, table.key == key)
            .limit(1)
        )
        for table in (NodeType, EdgeType)
    ]
    if not any(held):
        raise NotFound(f"{model.name} has no type {key}.")
    rows = await session.execute(
        select(DraftChange, User.username, ModelVersion)
        .join(ModelVersion, ModelVersion.id == DraftChange.version_id)
        .outerjoin(User, User.id == DraftChange.actor_id)
        .where(ModelVersion.model_id == model.id, DraftChange.target_key == key)
        .order_by(DraftChange.id.desc())
    )
    return [
        TypeChangeOut(
            **_out(c, name).model_dump(), version=v.number, version_state=v.state.value, published_at=v.published_at
        )
        for c, name, v in rows
    ]
