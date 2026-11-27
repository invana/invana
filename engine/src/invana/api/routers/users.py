"""``/api/users``: the people who sign in, for platform admins.

A platform admin lists users, adds one, and changes a user's email, display name, platform-admin flag, active flag
or password. They read and change people, never what a person owns. Every change is recorded as ``user_changed``
with what it was and became. The last active platform admin can be neither demoted nor switched off.
"""

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Query, status
from pydantic import BaseModel, ConfigDict, Field

from invana.api.auth.deps import PlatformAdminPrincipal
from invana.api.deps import AccessContextDep, DatabaseDep, RecorderDep
from invana.backend.access.identity.users import MAX_DISPLAY_NAME_LENGTH, change_user, create_user, list_users
from invana.backend.access.record.recorder import AccessAction

router = APIRouter(prefix="/api/users", tags=["users"])


class AdminUserOut(BaseModel):
    """A user as a platform admin sees them."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    username: str
    email: str
    display_name: str
    is_platform_admin: bool
    must_change_password: bool
    is_active: bool
    last_login_at: datetime | None
    created_at: datetime


class UsersOut(BaseModel):
    """One page of users by username, and how many match."""

    users: list[AdminUserOut]
    total: int


class NewUserIn(BaseModel):
    """A new user and the password they start with; they change it at their first sign-in."""

    model_config = ConfigDict(extra="forbid")

    username: str
    email: str
    display_name: str | None = Field(default=None, max_length=MAX_DISPLAY_NAME_LENGTH)
    is_platform_admin: bool = False
    password: str


class UserPatch(BaseModel):
    """What a platform admin may change; a field left out stays."""

    model_config = ConfigDict(extra="forbid")

    email: str | None = None
    display_name: str | None = None
    is_platform_admin: bool | None = None
    is_active: bool | None = None
    password: str | None = None


@router.get("")
async def users(
    _: PlatformAdminPrincipal,
    database: DatabaseDep,
    search: str | None = None,
    admin: bool | None = None,
    active: bool | None = None,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> UsersOut:
    """Users by username; ``search`` matches any part of the username, email or display name, ignoring case."""
    async with database.session() as session:
        found, total = await list_users(session, search=search, admin=admin, active=active, offset=offset, limit=limit)
        return UsersOut(users=[AdminUserOut.model_validate(u) for u in found], total=total)


@router.post("", status_code=status.HTTP_201_CREATED, responses={409: {}})
async def create(
    body: NewUserIn,
    principal: PlatformAdminPrincipal,
    database: DatabaseDep,
    recorder: RecorderDep,
    context: AccessContextDep,
) -> AdminUserOut:
    """Add a user, who changes the starting password at their first sign-in."""
    async with database.session() as session:
        user = await create_user(
            session,
            username=body.username,
            email=body.email,
            password=body.password,
            display_name=body.display_name,
            is_platform_admin=body.is_platform_admin,
            must_change_password=True,
        )
        out = AdminUserOut.model_validate(user)
    await recorder.record(
        AccessAction.USER_CHANGED,
        context,
        status=201,
        user_id=principal.user_id,
        username=principal.username,
        via=principal.via,
        detail={
            "username": out.username,
            "before": None,
            "after": {"email": out.email, "display_name": out.display_name, "is_platform_admin": out.is_platform_admin},
            "password_set": True,
        },
    )
    return out


@router.patch("/{user_id}", responses={404: {}, 409: {}})
async def change(
    user_id: uuid.UUID,
    body: UserPatch,
    principal: PlatformAdminPrincipal,
    database: DatabaseDep,
    recorder: RecorderDep,
    context: AccessContextDep,
) -> AdminUserOut:
    """Change a user's email, display name, platform-admin flag, active flag or password."""
    async with database.session() as session:
        user, before, after = await change_user(
            session,
            user_id,
            email=body.email,
            display_name=body.display_name,
            is_platform_admin=body.is_platform_admin,
            is_active=body.is_active,
            password=body.password,
        )
        out = AdminUserOut.model_validate(user)
    detail: dict[str, object] = {"username": out.username, "before": before, "after": after}
    if body.password is not None:
        detail["password_set"] = True
    await recorder.record(
        AccessAction.USER_CHANGED,
        context,
        status=200,
        user_id=principal.user_id,
        username=principal.username,
        via=principal.via,
        detail=detail,
    )
    return out
