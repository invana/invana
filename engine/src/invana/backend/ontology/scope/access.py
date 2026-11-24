"""Who may use a World: grants to roles and to people, checked on every read of the data.

A grant names a role or a user, never both. Admins use every World, so ``admin`` is never
stored. The default World is granted like any other, with a null ``world_id``; a new
Graph grants it to analysts and modellers (``grant_default``), and a new World lists no
one, so only admins use it until granted::

    await grant_default(session, graph)
    await require_world(session, graph, world, principal)   # WorldDenied when not granted
    ids = await usable_world_ids(session, graph, principal)  # None: every World (an admin)
    await set_world_access(session, graph, world, WorldAccessIn(roles=["analyst"], users=["ada"]))
"""

import uuid

from pydantic import BaseModel
from sqlalchemy import CheckConstraint, ColumnElement, Enum, ForeignKey, UniqueConstraint, delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from invana.backend.access.identity.models import Principal, User
from invana.backend.access.roles import Role
from invana.backend.core.db import Base, HasId
from invana.backend.graphs.graphs import Graph
from invana.backend.ontology.errors import WorldDenied, WorldInvalid
from invana.backend.ontology.scope.world import DEFAULT_WORLD, World

DEFAULT_GRANTS = (Role.ANALYST, Role.MODELLER)


class WorldAccess(HasId, Base):
    """One grant of a World: to a role or to a user."""

    __tablename__ = "world_access"
    __table_args__ = (
        UniqueConstraint("graph_id", "world_id", "role", "user_id", postgresql_nulls_not_distinct=True),
        CheckConstraint("(role IS NULL) <> (user_id IS NULL)", name="one_grantee"),
    )

    graph_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("graphs.id", ondelete="CASCADE"), index=True)
    world_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("worlds.id", ondelete="CASCADE"))  # null: default
    role: Mapped[Role | None] = mapped_column(
        Enum(Role, name="user_role", values_callable=lambda roles: [r.value for r in roles], create_type=False)
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))


class WorldAccessIn(BaseModel):
    """Who may use a World: roles and people by username. Admins always may."""

    roles: list[Role] = []
    users: list[str] = []


class GrantedUser(BaseModel):
    """A person a World is granted to."""

    username: str
    display_name: str
    role: Role


class WorldAccessOut(BaseModel):
    """Who may use a World, besides admins."""

    roles: list[Role]
    users: list[GrantedUser]


def _of(graph: Graph, world: World | None) -> tuple[ColumnElement[bool], ColumnElement[bool]]:
    world_id = world.id if world else None
    return (
        WorldAccess.graph_id == graph.id,
        WorldAccess.world_id.is_(None) if world_id is None else WorldAccess.world_id == world_id,
    )


async def may_use(session: AsyncSession, graph: Graph, world: World | None, principal: Principal) -> bool:
    """Whether ``principal`` may use ``world`` (``None``: the default World)."""
    if principal.is_admin:
        return True
    found = await session.scalar(
        select(WorldAccess.id)
        .where(*_of(graph, world), or_(WorldAccess.role == principal.role, WorldAccess.user_id == principal.user_id))
        .limit(1)
    )
    return found is not None


async def require_world(session: AsyncSession, graph: Graph, world: World | None, principal: Principal) -> None:
    """Raise ``WorldDenied`` unless ``principal`` may use ``world``."""
    if not await may_use(session, graph, world, principal):
        name = world.name if world else DEFAULT_WORLD
        raise WorldDenied(
            f"You may not use the World {name!r} in {graph.name}.",
            graph=graph.name,
            world_id=world.id if world else None,
        )


async def usable_world_ids(session: AsyncSession, graph: Graph, principal: Principal) -> set[uuid.UUID | None] | None:
    """The Worlds ``principal`` may use, ``None`` among them for the default World; ``None`` means every one."""
    if principal.is_admin:
        return None
    rows = await session.scalars(
        select(WorldAccess.world_id).where(
            WorldAccess.graph_id == graph.id,
            or_(WorldAccess.role == principal.role, WorldAccess.user_id == principal.user_id),
        )
    )
    return set(rows)


async def world_access(session: AsyncSession, graph: Graph, world: World | None) -> WorldAccessOut:
    """Who may use ``world`` (``None``: the default World), roles first, then people by username."""
    rows = list(await session.scalars(select(WorldAccess).where(*_of(graph, world))))
    roles = sorted((r.role for r in rows if r.role is not None), key=list(Role).index)
    ids = [r.user_id for r in rows if r.user_id is not None]
    users = list(await session.scalars(select(User).where(User.id.in_(ids)).order_by(User.username))) if ids else []
    return WorldAccessOut(
        roles=roles,
        users=[GrantedUser(username=u.username, display_name=u.display_name, role=u.role) for u in users],
    )


async def set_world_access(
    session: AsyncSession, graph: Graph, world: World | None, data: WorldAccessIn
) -> WorldAccessOut:
    """Replace who may use ``world``; ``admin`` and an unknown username are refused."""
    if Role.ADMIN in data.roles:
        raise WorldInvalid("Admins use every World; grant analysts or modellers.")
    names = list(dict.fromkeys(u.strip().lower() for u in data.users))
    users = list(await session.scalars(select(User).where(User.username.in_(names)))) if names else []
    missing = sorted(set(names) - {u.username for u in users})
    if missing:
        raise WorldInvalid(f"No user named {', '.join(repr(m) for m in missing)}.")
    await session.execute(delete(WorldAccess).where(*_of(graph, world)))
    world_id = world.id if world else None
    session.add_all(WorldAccess(graph_id=graph.id, world_id=world_id, role=r) for r in dict.fromkeys(data.roles))
    session.add_all(WorldAccess(graph_id=graph.id, world_id=world_id, user_id=u.id) for u in users)
    await session.flush()
    return await world_access(session, graph, world)


async def grant_default(session: AsyncSession, graph: Graph) -> None:
    """Grant a new Graph's default World to analysts and modellers."""
    session.add_all(WorldAccess(graph_id=graph.id, world_id=None, role=r) for r in DEFAULT_GRANTS)
    await session.flush()
