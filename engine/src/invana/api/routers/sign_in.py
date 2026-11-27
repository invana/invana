"""OAuth sign-in for a connection: start, the callback, the pending state, and sign out.

A person starts a sign-in for a saved connection or for unsaved settings and
opens the authorization URL in a new window; the authorization server sends that
window to ``/api/oauth/callback``, which carries no Invana session, so the
single-use ``state`` is its proof. The form polls the pending sign-in until it
is signed in or failed, then saves the settings with its ``oauth_pending_id``.
Signing in and out is recorded as ``connection_updated`` with the account's
name, never a token; no route returns a token.
"""

import html
import uuid
from typing import Literal

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from invana.api.auth.deps import CurrentPrincipal
from invana.api.deps import AccessContextDep, DatabaseDep, RecorderDep
from invana.backend.access.identity.models import User
from invana.backend.access.record.recorder import AccessAction
from invana.backend.connectors.connections import connector_kind, get_connection
from invana.backend.connectors.pool import ConnectorPool
from invana.backend.connectors.sources.tools.sign_in import (
    finish_sign_in,
    get_pending,
    sign_out,
    start_sign_in,
)
from invana.backend.core.errors import NotFound, ValidationFailed
from invana.backend.core.secrets import SecretBox

router = APIRouter(tags=["connections"])

CALLBACK = "/api/oauth/callback"


class StartIn(BaseModel):
    """What to sign in to: a saved connection, or unsaved settings' kind and URL; a client when the server needs one."""

    connection_id: uuid.UUID | None = None
    kind: str | None = None
    url: str | None = None
    client_id: str | None = None  # registered by the person, for a server without client registration
    client_secret: str | None = None


class StartOut(BaseModel):
    """A started sign-in to open in a new window, or the client ID and secret it needs first."""

    issuer: str
    redirect_uri: str  # what a person registers at a server without client registration
    needs_client: bool
    pending_id: uuid.UUID | None
    authorize_url: str | None


class PendingOut(BaseModel):
    """Where a sign-in stands while the form waits."""

    status: Literal["waiting", "signed_in", "failed"]
    account: str | None
    error: str | None


class SignOutOut(BaseModel):
    """Whether the server revoked the tokens; they are deleted either way."""

    revoked: bool


def _box(request: Request) -> SecretBox:
    return request.app.state.secret_box


def _pool(request: Request) -> ConnectorPool:
    return request.app.state.connector_pool


def _redirect_uri(request: Request) -> str:
    return f"{request.app.state.settings.public_url}{CALLBACK}"


@router.post("/api/connections/oauth/start")
async def start(body: StartIn, request: Request, principal: CurrentPrincipal, database: DatabaseDep) -> StartOut:
    """Discover the server's OAuth, register Invana when it can, and return the URL to sign in at."""
    if body.connection_id is not None:
        async with database.session() as session:
            connection = await get_connection(session, body.connection_id, principal.user_id)
        kind, url = connection.kind, str(connection.config.get("url") or "")
    elif body.kind and body.url:
        kind, url = body.kind, body.url
    else:
        raise ValidationFailed("Give a connection_id, or the kind and url of unsaved settings.")
    cls = connector_kind(kind)
    if not cls.oauth:
        raise ValidationFailed(f"{cls.manifest.title} does not sign in with OAuth.")
    started = await start_sign_in(
        database,
        _box(request),
        started_by=principal.user_id,
        kind=kind,
        url=url,
        redirect_uri=_redirect_uri(request),
        connection_id=body.connection_id,
        client_id=body.client_id,
        client_secret=body.client_secret,
    )
    return StartOut(
        issuer=started.issuer,
        redirect_uri=_redirect_uri(request),
        needs_client=started.needs_client,
        pending_id=started.pending_id,
        authorize_url=started.authorize_url,
    )


def _page(title: str, message: str, status_code: int) -> HTMLResponse:
    body = (
        f"<!doctype html><meta charset=utf-8><title>{html.escape(title)}</title>"
        f"<p>{html.escape(message)}</p><p>You can close this window.</p>"
        "<script>window.close()</script>"
    )
    return HTMLResponse(body, status_code=status_code)


@router.get(CALLBACK, include_in_schema=False)
async def callback(
    request: Request,
    database: DatabaseDep,
    recorder: RecorderDep,
    context: AccessContextDep,
    state: str = "",
    code: str | None = None,
    error: str | None = None,
    error_description: str | None = None,
) -> HTMLResponse:
    """Where the authorization server sends the person back: exchange the code, keep the tokens, close the window."""
    try:
        async with database.session() as session:
            pending = await finish_sign_in(
                session,
                _box(request),
                state=state,
                code=code,
                error=" — ".join(filter(None, (error, error_description))) or None,
                redirect_uri=_redirect_uri(request),
            )
            connection = (
                await get_connection(session, pending.connection_id, pending.started_by)
                if pending.connection_id
                else None
            )
            user = await session.get(User, pending.started_by)
    except NotFound as unknown:
        return _page("Sign-in not found", unknown.detail, 400)
    if pending.status != "signed_in":
        return _page("Sign-in failed", pending.error or "The sign-in failed.", 400)
    if connection is not None:
        await _pool(request).drop(connection.id)
        await recorder.record(
            AccessAction.CONNECTION_UPDATED,
            context,
            status=200,
            user_id=pending.started_by,
            username=user.username if user else None,
            detail={"name": connection.name, "kind": connection.kind, "sign_in": {"account": pending.account}},
        )
    return _page("Signed in", f"Signed in as {pending.account}.", 200)


@router.get("/api/connections/oauth/{pending_id}")
async def pending_state(pending_id: uuid.UUID, principal: CurrentPrincipal, database: DatabaseDep) -> PendingOut:
    """Where the caller's sign-in stands: waiting, signed in as an account, or failed and why."""
    async with database.session() as session:
        pending = await get_pending(session, pending_id, principal.user_id)
    return PendingOut(status=pending.status, account=pending.account, error=pending.error)  # type: ignore[arg-type]


@router.delete("/api/connections/{connection_id}/oauth")
async def delete_sign_in(
    connection_id: uuid.UUID,
    request: Request,
    principal: CurrentPrincipal,
    database: DatabaseDep,
    recorder: RecorderDep,
    context: AccessContextDep,
) -> SignOutOut:
    """Sign a connection out: ask the server to revoke its tokens, and delete them."""
    async with database.session() as session:
        connection, revoked = await sign_out(session, _box(request), connection_id, principal.user_id)
    await _pool(request).drop(connection_id)
    await recorder.record(
        AccessAction.CONNECTION_UPDATED,
        context,
        status=200,
        user_id=principal.user_id,
        username=principal.username,
        via=principal.via,
        detail={"name": connection.name, "kind": connection.kind, "sign_out": {"revoked": revoked}},
    )
    return SignOutOut(revoked=revoked)
