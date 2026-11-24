"""``/api/users``: the people who sign in, for admins.

Listing only for now: the World modal's people picker reads it. Adding users and changing their role is
``invana users`` until Admin > Users is built.
"""

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Query
from pydantic import BaseModel, ConfigDict

from invana.api.auth.deps import AdminPrincipal
from invana.api.deps import DatabaseDep
from invana.backend.access.identity.users import list_users
from invana.backend.access.roles import Role

router = APIRouter(prefix="/api/users", tags=["users"])


class AdminUserOut(BaseModel):
    """A user as an admin sees them."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    username: str
    email: str
    display_name: str
    role: Role
    is_active: bool
    last_login_at: datetime | None
    created_at: datetime


class UsersOut(BaseModel):
    """One page of users by username, and how many match."""

    users: list[AdminUserOut]
    total: int


@router.get("")
async def users(
    _: AdminPrincipal,
    database: DatabaseDep,
    search: str | None = None,
    role: Role | None = None,
    active: bool | None = None,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> UsersOut:
    """Users by username; ``search`` matches any part of the username, email or display name, ignoring case."""
    async with database.session() as session:
        found, total = await list_users(session, search=search, role=role, active=active, offset=offset, limit=limit)
        return UsersOut(users=[AdminUserOut.model_validate(u) for u in found], total=total)
