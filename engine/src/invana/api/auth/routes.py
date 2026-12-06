"""``/api/auth``: sign in, refresh, sign out, the current user, and API keys.

Sign-in returns a short-lived access token in the body and sets the refresh
token as an httpOnly cookie scoped to ``/api/auth``, so page scripts never see it.
"""

import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Cookie, Query, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from invana.api.auth.deps import CurrentPrincipal
from invana.api.deps import AccessContextDep, DatabaseDep, RecorderDep, SettingsDep, mark_recorded
from invana.backend.access.auth.api_key import (
    MAX_NAME_LENGTH,
    act_as,
    create_api_key,
    list_api_keys,
    revoke_api_key,
)
from invana.backend.access.auth.tokens import (
    RefreshRefused,
    issue_access_token,
    issue_refresh_token,
    revoke_refresh_token,
    rotate_refresh_token,
)
from invana.backend.access.identity.models import User
from invana.backend.access.identity.users import (
    MAX_DISPLAY_NAME_LENGTH,
    authenticate,
    change_own_password,
    change_profile,
    deactivate_user,
    get_user,
    is_last_admin,
)
from invana.backend.access.record.recorder import AccessAction, Outcome, list_sign_ins
from invana.backend.ai.agents import get_agent
from invana.backend.connectors.storage import ensure_default_storage
from invana.backend.core.config import Environment, Settings
from invana.backend.core.db import Database
from invana.backend.core.errors import InvanaError, NotAuthenticated, ValidationFailed
from invana.backend.core.logging import get_logger

log = get_logger(__name__)

REFRESH_COOKIE = "invana_refresh"
REFRESH_PATH = "/api/auth"

router = APIRouter(prefix="/api/auth", tags=["auth"])


class SignIn(BaseModel):
    """A username and password."""

    username: str
    password: str


class UserOut(BaseModel):
    """A user as the API shows them."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    username: str
    email: str
    display_name: str
    is_platform_admin: bool
    must_change_password: bool


class ProfileOut(UserOut):
    """The signed-in user, and whether they are the only active platform admin and so cannot deactivate themselves."""

    last_admin: bool


class SignInEventOut(BaseModel):
    """One sign-in, or a failed attempt that named the user."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    occurred_at: datetime
    outcome: Outcome
    via: str | None
    ip: str | None
    user_agent: str | None


class SignInsOut(BaseModel):
    """One page of the user's sign-ins, newest first."""

    sign_ins: list[SignInEventOut]
    total: int


class ProfileIn(BaseModel):
    """What a user may change about themselves; a new username or email needs the current password."""

    model_config = ConfigDict(extra="forbid")

    display_name: str | None = Field(default=None, min_length=1, max_length=MAX_DISPLAY_NAME_LENGTH)
    username: str | None = None
    email: str | None = None
    current_password: str | None = None


class PasswordIn(BaseModel):
    """The current password and the one to replace it."""

    current_password: str
    new_password: str


class DeactivateIn(BaseModel):
    """The caller's own username, typed to confirm."""

    username: str


class TokenOut(BaseModel):
    """A fresh access token and the user it belongs to."""

    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int  # seconds
    user: UserOut


class ApiKeyIn(BaseModel):
    """What a new API key is for, optionally when it expires, and the agent it acts as over MCP."""

    name: str = Field(min_length=1, max_length=MAX_NAME_LENGTH)
    expires_in_days: int | None = Field(default=None, ge=1, le=3650)
    agent_id: uuid.UUID | None = None


class ActsAsIn(BaseModel):
    """The agent a key acts as over MCP; null: none, and the key cannot use ``/mcp``."""

    agent_id: uuid.UUID | None


class ApiKeyOut(BaseModel):
    """An API key without its secret."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    prefix: str
    expires_at: datetime | None
    last_used_at: datetime | None
    created_at: datetime
    agent_id: uuid.UUID | None  # the agent it acts as over MCP


class NewApiKeyOut(BaseModel):
    """A just-created API key; ``key`` is shown this once."""

    id: uuid.UUID
    name: str
    prefix: str
    key: str
    expires_at: datetime | None
    agent_id: uuid.UUID | None


RefreshCookie = Annotated[str | None, Cookie(alias=REFRESH_COOKIE)]


async def _profile(session: AsyncSession, user: User) -> ProfileOut:
    return ProfileOut(**UserOut.model_validate(user).model_dump(), last_admin=await is_last_admin(session, user))


def _signed_in(
    response: Response, user: User, refresh_token: str, settings: Settings, auth_time: datetime | None = None
) -> TokenOut:
    response.set_cookie(
        REFRESH_COOKIE,
        refresh_token,
        max_age=settings.refresh_token_days * 24 * 60 * 60,
        path=REFRESH_PATH,
        httponly=True,
        samesite="strict",
        secure=settings.env is Environment.PRODUCTION,
    )
    access = issue_access_token(user, settings, auth_time)
    return TokenOut(access_token=access.token, expires_in=access.expires_in, user=UserOut.model_validate(user))


async def _default_storage(request: Request, database: Database, settings: Settings, user_id: uuid.UUID) -> None:
    """Give a user their default storage on a sign-in, once; a store the engine cannot make only logs a warning."""
    if settings.env is Environment.TEST:  # tests make it on purpose
        return
    try:
        async with database.session() as session:
            made = await ensure_default_storage(session, request.app.state.secret_box, settings, user_id)
        if made is not None:
            log.info("default_storage_picked", connection=made.name)
    except (InvanaError, SQLAlchemyError) as error:
        log.warning("default_storage_not_picked", error=str(error))


@router.post("/login")
async def login(
    body: SignIn,
    request: Request,
    response: Response,
    database: DatabaseDep,
    settings: SettingsDep,
    recorder: RecorderDep,
    context: AccessContextDep,
) -> TokenOut:
    """Sign in with a username and password."""
    try:
        async with database.session() as session:
            user = await authenticate(session, body.username, body.password)
            refresh_token = await issue_refresh_token(session, user, settings)
    except NotAuthenticated:
        await recorder.record(
            AccessAction.SIGN_IN_FAILED, context, status=401, username=body.username.strip().lower(), via="password"
        )
        mark_recorded(request)
        raise
    await recorder.record(
        AccessAction.SIGN_IN, context, status=200, user_id=user.id, username=user.username, via="password"
    )
    await _default_storage(request, database, settings, user.id)
    return _signed_in(response, user, refresh_token, settings)


@router.post("/refresh")
async def refresh(
    request: Request,
    response: Response,
    database: DatabaseDep,
    settings: SettingsDep,
    recorder: RecorderDep,
    context: AccessContextDep,
    refresh_token: RefreshCookie = None,
) -> TokenOut:
    """Trade the refresh cookie for a new access token and a rotated cookie.

    Only a reused token is recorded: every signed-out page load refreshes with
    no cookie, and those are not security events.
    """
    mark_recorded(request)
    if refresh_token is None:
        raise NotAuthenticated("Sign in to continue.")
    async with database.session() as session:
        rotated = await rotate_refresh_token(session, refresh_token, settings)
    if isinstance(rotated, RefreshRefused):
        if rotated is RefreshRefused.REUSED:
            await recorder.record(AccessAction.REFRESH_REUSED, context, status=401, via="refresh_token")
        raise NotAuthenticated("Your session has ended. Sign in again.")
    user, successor, auth_time = rotated
    return _signed_in(response, user, successor, settings, auth_time)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    database: DatabaseDep, recorder: RecorderDep, context: AccessContextDep, refresh_token: RefreshCookie = None
) -> Response:
    """Sign out: revoke this sign-in's refresh tokens and clear the cookie."""
    if refresh_token is not None:
        async with database.session() as session:
            user = await revoke_refresh_token(session, refresh_token)
        if user is not None:
            await recorder.record(
                AccessAction.SIGN_OUT, context, status=204, user_id=user.id, username=user.username, via="refresh_token"
            )
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    response.delete_cookie(REFRESH_COOKIE, path=REFRESH_PATH)
    return response


@router.get("/me")
async def me(principal: CurrentPrincipal, database: DatabaseDep) -> ProfileOut:
    """Return the signed-in user."""
    async with database.session() as session:
        user = await get_user(session, principal.user_id)
        if user is None:
            raise NotAuthenticated("Sign in to continue.")
        return await _profile(session, user)


@router.get("/sign-ins")
async def sign_ins(
    principal: CurrentPrincipal,
    database: DatabaseDep,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=50)] = 10,
) -> SignInsOut:
    """The signed-in user's own sign-ins and the failed attempts that named them, newest first."""
    async with database.session() as session:
        page = await list_sign_ins(session, principal.user_id, principal.username, offset=offset, limit=limit)
    return SignInsOut(sign_ins=[SignInEventOut.model_validate(e) for e in page.events], total=page.total)


@router.patch("/me", responses={403: {}, 409: {}, 429: {}})
async def update_me(
    body: ProfileIn,
    principal: CurrentPrincipal,
    database: DatabaseDep,
    recorder: RecorderDep,
    context: AccessContextDep,
) -> ProfileOut:
    """Change the signed-in user's display name, username or email."""
    async with database.session() as session:
        user, change = await change_profile(
            session,
            principal.user_id,
            display_name=body.display_name,
            username=body.username,
            email=body.email,
            current_password=body.current_password,
        )
        out = await _profile(session, user)
    await recorder.record(
        AccessAction.USER_CHANGED,
        context,
        status=200,
        user_id=principal.user_id,
        username=out.username,
        via=principal.via,
        detail={"before": change.before, "after": change.after, "self": True},
    )
    return out


@router.post("/password", status_code=status.HTTP_204_NO_CONTENT, responses={403: {}})
async def change_password(
    body: PasswordIn,
    principal: CurrentPrincipal,
    database: DatabaseDep,
    recorder: RecorderDep,
    context: AccessContextDep,
    refresh_token: RefreshCookie = None,
) -> None:
    """Change the signed-in user's password; their other sign-ins end, their API keys stay."""
    async with database.session() as session:
        await change_own_password(session, principal.user_id, body.current_password, body.new_password, refresh_token)
    await recorder.record(
        AccessAction.PASSWORD_CHANGED,
        context,
        status=204,
        user_id=principal.user_id,
        username=principal.username,
        via=principal.via,
    )


@router.post("/deactivate", status_code=status.HTTP_204_NO_CONTENT, responses={409: {}})
async def deactivate(
    body: DeactivateIn,
    principal: CurrentPrincipal,
    database: DatabaseDep,
    recorder: RecorderDep,
    context: AccessContextDep,
) -> Response:
    """Deactivate the signed-in user's own account; the last active platform admin is refused."""
    if body.username.strip().lower() != principal.username:
        raise ValidationFailed("Type your own username to confirm.")
    async with database.session() as session:
        await deactivate_user(session, principal.user_id)
    await recorder.record(
        AccessAction.USER_CHANGED,
        context,
        status=204,
        user_id=principal.user_id,
        username=principal.username,
        via=principal.via,
        detail={"before": {"is_active": True}, "after": {"is_active": False}, "self": True},
    )
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    response.delete_cookie(REFRESH_COOKIE, path=REFRESH_PATH)
    return response


@router.post("/api-keys", status_code=status.HTTP_201_CREATED)
async def create_key(
    body: ApiKeyIn,
    principal: CurrentPrincipal,
    database: DatabaseDep,
    settings: SettingsDep,
    recorder: RecorderDep,
    context: AccessContextDep,
) -> NewApiKeyOut:
    """Create an API key for the signed-in user, acting as one of their agents or none."""
    async with database.session() as session:
        if body.agent_id is not None:
            await get_agent(session, principal, settings, body.agent_id)  # another person's is not found
        new = await create_api_key(session, principal.user_id, body.name, body.expires_in_days, body.agent_id)
    key = new.api_key
    await recorder.record(
        AccessAction.API_KEY_CREATED,
        context,
        status=201,
        user_id=principal.user_id,
        username=principal.username,
        via=principal.via,
        detail={"name": key.name, "prefix": key.prefix, "agent_id": str(key.agent_id) if key.agent_id else None},
    )
    return NewApiKeyOut(
        id=key.id, name=key.name, prefix=key.prefix, key=new.key, expires_at=key.expires_at, agent_id=key.agent_id
    )


@router.get("/api-keys")
async def list_keys(principal: CurrentPrincipal, database: DatabaseDep) -> list[ApiKeyOut]:
    """List the signed-in user's live API keys."""
    async with database.session() as session:
        return [ApiKeyOut.model_validate(k) for k in await list_api_keys(session, principal.user_id)]


@router.patch("/api-keys/{key_id}", responses={404: {}})
async def change_key(
    key_id: uuid.UUID,
    body: ActsAsIn,
    principal: CurrentPrincipal,
    database: DatabaseDep,
    settings: SettingsDep,
    recorder: RecorderDep,
    context: AccessContextDep,
) -> ApiKeyOut:
    """Set the agent one of the signed-in user's keys acts as over MCP, or none."""
    async with database.session() as session:
        if body.agent_id is not None:
            await get_agent(session, principal, settings, body.agent_id)  # another person's is not found
        key = await act_as(session, principal.user_id, key_id, body.agent_id)
        out = ApiKeyOut.model_validate(key)
    await recorder.record(
        AccessAction.API_KEY_CHANGED,
        context,
        status=200,
        user_id=principal.user_id,
        username=principal.username,
        via=principal.via,
        detail={"name": out.name, "prefix": out.prefix, "agent_id": str(out.agent_id) if out.agent_id else None},
    )
    return out


@router.delete("/api-keys/{key_id}", status_code=status.HTTP_204_NO_CONTENT, responses={404: {}})
async def revoke_key(
    key_id: uuid.UUID,
    principal: CurrentPrincipal,
    database: DatabaseDep,
    recorder: RecorderDep,
    context: AccessContextDep,
) -> None:
    """Revoke one of the signed-in user's API keys."""
    async with database.session() as session:
        key = await revoke_api_key(session, principal.user_id, key_id)
    await recorder.record(
        AccessAction.API_KEY_REVOKED,
        context,
        status=204,
        user_id=principal.user_id,
        username=principal.username,
        via=principal.via,
        detail={"name": key.name, "prefix": key.prefix},
    )
