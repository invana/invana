"""Signing a connection in with OAuth: the clients, the pending sign-ins, the stored tokens, and their refresh.

An admin starts a sign-in for a saved connection or for unsaved settings; the
authorization server sends their browser back to the callback with the ``state``,
which is the only proof the callback has, so it is random, single-use and lives
ten minutes. The tokens land on the pending sign-in, and on the connection when
it is saved; unsaved settings take them when they are saved::

    started = await start_sign_in(session, box, started_by=admin.id, kind="mcp-server", url=url,
                                  redirect_uri=redirect)          # Started: authorize_url, pending_id
    pending = await finish_sign_in(session, box, state=state, code=code, redirect_uri=redirect)
    connection.oauth = await claim_pending(session, pending_id, started_by=admin.id, kind=…, url=…)

A saved connection's connector reads its token through ``TokenSource``, which
refreshes it when under a minute remains, or once after a 401, holding the
connection's row lock so two engines never spend one refresh token. Tokens are
never returned, logged or recorded. The OAuth calls themselves are in
``oauth.py``, imported here only when a sign-in or refresh runs, as it needs the
``mcp`` SDK.
"""

import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel
from sqlalchemy import ForeignKey, LargeBinary, UniqueConstraint, delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from invana.backend.connectors.connections import Connection, get_connection
from invana.backend.core.db import Base, Database, HasCreatedAt, HasId, HasTimestamps, utcnow
from invana.backend.core.errors import NotFound, SourceRefused, ValidationFailed
from invana.backend.core.logging import get_logger
from invana.backend.core.secrets import SecretBox

if TYPE_CHECKING:
    from invana.backend.connectors.sources.tools.oauth import Client, Discovery

log = get_logger(__name__)

PENDING_FOR = timedelta(minutes=10)  # from start to callback
SIGNED_IN_WAITS = timedelta(hours=1)  # unsaved settings, signed in, waiting for Save
REFRESH_BEFORE = 60  # seconds left on an access token that start a refresh

type Status = Literal["waiting", "signed_in", "failed"]


class OAuthClient(HasId, HasTimestamps, Base):
    """A client an admin registered for Invana at a server without client registration (GitHub).

    A server with client registration gets a new client at each sign-in, kept with
    that sign-in's tokens, so a server that forgets a registration never strands one.
    """

    __tablename__ = "oauth_clients"
    __table_args__ = (UniqueConstraint("issuer", "redirect_uri"),)

    issuer: Mapped[str]  # the authorization server
    redirect_uri: Mapped[str]
    client_id: Mapped[str]
    client_secret: Mapped[bytes | None] = mapped_column(LargeBinary)  # encrypted; null for a public client
    auth_method: Mapped[str]  # client_secret_post · none


class OAuthPending(HasId, HasCreatedAt, Base):
    """A sign-in between its start and Save: the state, the verifier, and then the tokens."""

    __tablename__ = "oauth_pending"

    state: Mapped[str] = mapped_column(unique=True)
    started_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    connection_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("connections.id", ondelete="CASCADE"))
    kind: Mapped[str]
    url: Mapped[str]
    status: Mapped[str] = mapped_column(default="waiting")  # waiting · signed_in · failed
    account: Mapped[str | None]  # once signed in
    error: Mapped[str | None]  # why it failed
    secrets: Mapped[bytes] = mapped_column(LargeBinary)  # encrypted: the verifier and endpoints, then the tokens
    expires_at: Mapped[datetime]


class KeptClient(BaseModel):
    """The client a sign-in was made with, kept with it to refresh and revoke its tokens."""

    client_id: str
    client_secret: str | None
    auth_method: str

    def as_client(self) -> Client:
        """The client, as the OAuth calls take it."""
        from invana.backend.connectors.sources.tools.oauth import Client  # noqa: PLC0415 - needs the mcp SDK

        return Client(self.client_id, self.client_secret, self.auth_method)


class SignIn(BaseModel):
    """A connection's tokens and what renews them; stored encrypted in ``connections.oauth``."""

    issuer: str
    resource: str
    token_endpoint: str
    revocation_endpoint: str | None
    client: KeptClient
    access_token: str
    refresh_token: str | None
    expires_at: float | None  # epoch seconds
    scopes: list[str]
    account: str
    signed_in_at: datetime
    failed: str | None = None  # why the last refresh failed: the connection signs in again

    def expiring(self) -> bool:
        """Whether under a minute remains on the access token."""
        return self.expires_at is not None and self.expires_at - time.time() < REFRESH_BEFORE


class PendingSecrets(BaseModel):
    """What a pending sign-in keeps encrypted."""

    verifier: str
    issuer: str
    resource: str
    token_endpoint: str
    revocation_endpoint: str | None
    client: KeptClient
    sign_in: SignIn | None = None


@dataclass(frozen=True)
class Started:
    """A started sign-in, or the client ID and secret it needs first."""

    issuer: str
    needs_client: bool
    pending_id: uuid.UUID | None = None
    authorize_url: str | None = None


def read_sign_in(connection: Connection, box: SecretBox) -> SignIn | None:
    """The connection's stored sign-in, or None when it is not signed in."""
    return SignIn.model_validate(box.decrypt(connection.oauth)) if connection.oauth else None


def _seal(box: SecretBox, model: BaseModel) -> bytes:
    return box.encrypt(model.model_dump(mode="json"))


def _kept(client: Client) -> KeptClient:
    return KeptClient(client_id=client.client_id, client_secret=client.client_secret, auth_method=client.auth_method)


async def _admin_client(
    session: AsyncSession, box: SecretBox, issuer: str, redirect_uri: str, given: Client | None
) -> KeptClient | None:
    """The client an admin registered at ``issuer``, stored first when ``given``; None when there is none."""
    row = await session.scalar(
        select(OAuthClient).where(OAuthClient.issuer == issuer, OAuthClient.redirect_uri == redirect_uri)
    )
    if given is not None:
        row = row or OAuthClient(issuer=issuer, redirect_uri=redirect_uri)
        row.client_id = given.client_id
        row.client_secret = box.encrypt({"client_secret": given.client_secret}) if given.client_secret else None
        row.auth_method = given.auth_method
        session.add(row)
    if row is None:
        return None
    secret = box.decrypt(row.client_secret)["client_secret"] if row.client_secret else None
    return KeptClient(client_id=row.client_id, client_secret=secret, auth_method=row.auth_method)


async def start_sign_in(
    database: Database,
    box: SecretBox,
    *,
    started_by: uuid.UUID,
    kind: str,
    url: str,
    redirect_uri: str,
    connection_id: uuid.UUID | None = None,
    client_id: str | None = None,
    client_secret: str | None = None,
) -> Started:
    """Discover the server's OAuth, pick or register Invana's client, and open a pending sign-in.

    An admin's client for the server comes first; else Invana registers a new one
    when the server offers registration; else the sign-in needs a client first.
    """
    from invana.backend.connectors.sources.tools import oauth  # noqa: PLC0415 - needs the mcp SDK

    found = await oauth.discover(url)
    given = (
        oauth.Client(client_id, client_secret or None, "client_secret_post" if client_secret else "none")
        if client_id
        else None
    )
    async with database.session() as session:
        await session.execute(delete(OAuthPending).where(OAuthPending.expires_at < utcnow()))
        client = await _admin_client(session, box, found.issuer, redirect_uri, given)
    if client is None:
        if found.registration_endpoint is None:
            return Started(issuer=found.issuer, needs_client=True)
        client = _kept(await oauth.register(found, redirect_uri))
    return await _open_pending(database, box, found, client, started_by, kind, url, redirect_uri, connection_id)


async def _open_pending(
    database: Database,
    box: SecretBox,
    found: Discovery,
    client: KeptClient,
    started_by: uuid.UUID,
    kind: str,
    url: str,
    redirect_uri: str,
    connection_id: uuid.UUID | None,
) -> Started:
    from invana.backend.connectors.sources.tools import oauth  # noqa: PLC0415 - needs the mcp SDK

    state = oauth.new_state()
    verifier, challenge = oauth.pkce()
    kept = PendingSecrets(
        verifier=verifier,
        issuer=found.issuer,
        resource=found.resource,
        token_endpoint=found.token_endpoint,
        revocation_endpoint=found.revocation_endpoint,
        client=client,
    )
    pending = OAuthPending(
        state=state,
        started_by=started_by,
        connection_id=connection_id,
        kind=kind,
        url=url,
        secrets=_seal(box, kept),
        expires_at=utcnow() + PENDING_FOR,
    )
    async with database.session() as session:
        session.add(pending)
        await session.flush()
    return Started(
        issuer=found.issuer,
        needs_client=False,
        pending_id=pending.id,
        authorize_url=oauth.authorize_url(found, client.as_client(), redirect_uri, state, challenge),
    )


async def finish_sign_in(
    session: AsyncSession, box: SecretBox, *, state: str, code: str | None, error: str | None, redirect_uri: str
) -> OAuthPending:
    """Exchange the callback's code for tokens; ``NotFound`` for an unknown, used or stale ``state``.

    A saved connection takes the tokens at once; unsaved settings take them on Save.
    The row stays locked until the caller's transaction ends, so a second callback
    with the same ``state`` waits and then finds it used.
    """
    from invana.backend.connectors.sources.tools import oauth  # noqa: PLC0415 - needs the mcp SDK

    pending = await session.scalar(select(OAuthPending).where(OAuthPending.state == state).with_for_update())
    if pending is None or pending.status != "waiting" or pending.expires_at < utcnow():
        raise NotFound("This sign-in is unknown, already used or expired; start it again.")
    if error or not code:
        pending.status, pending.error = "failed", error or "The server sent no code."
        return pending
    kept = PendingSecrets.model_validate(box.decrypt(pending.secrets))
    try:
        tokens = await oauth.exchange(
            kept.token_endpoint, kept.client.as_client(), code, kept.verifier, redirect_uri, kept.resource
        )
    except (SourceRefused, ValidationFailed) as refused:
        pending.status, pending.error = "failed", refused.detail
        return pending
    except Exception as failure:  # an unreachable server, or anything else: the sign-in failed
        pending.status, pending.error = "failed", str(failure) or type(failure).__name__
        return pending
    sign_in = SignIn(
        issuer=kept.issuer,
        resource=kept.resource,
        token_endpoint=kept.token_endpoint,
        revocation_endpoint=kept.revocation_endpoint,
        client=kept.client,
        access_token=tokens.access_token,
        refresh_token=tokens.refresh_token,
        expires_at=tokens.expires_at,
        scopes=tokens.scopes,
        account=tokens.account or urlsplit(kept.issuer).hostname or kept.issuer,
        signed_in_at=utcnow(),
    )
    pending.status, pending.account = "signed_in", sign_in.account
    pending.secrets = _seal(box, kept.model_copy(update={"sign_in": sign_in}))
    pending.expires_at = utcnow() + SIGNED_IN_WAITS
    if pending.connection_id is not None:
        connection = await get_connection(session, pending.connection_id, pending.started_by)
        connection.oauth = _seal(box, sign_in)
    return pending


async def get_pending(session: AsyncSession, pending_id: uuid.UUID, started_by: uuid.UUID) -> OAuthPending:
    """A pending sign-in its starter may read; anyone else's is ``NotFound``."""
    pending = await session.get(OAuthPending, pending_id)
    if pending is None or pending.started_by != started_by:
        raise NotFound("No such sign-in.")
    return pending


def pending_sign_in(pending: OAuthPending, box: SecretBox, *, kind: str, url: str) -> SignIn:
    """The tokens a signed-in pending sign-in holds for ``kind`` at ``url``; ``ValidationFailed`` otherwise."""
    if pending.status != "signed_in" or pending.expires_at < utcnow():
        raise ValidationFailed("This sign-in has not finished, or it expired; sign in again.")
    if (pending.kind, pending.url) != (kind, url):
        raise ValidationFailed("This sign-in was for another server; sign in again.")
    sign_in = PendingSecrets.model_validate(box.decrypt(pending.secrets)).sign_in
    if sign_in is None:
        raise ValidationFailed("This sign-in holds no tokens; sign in again.")
    return sign_in


async def claim_pending(
    session: AsyncSession, box: SecretBox, pending_id: uuid.UUID, *, started_by: uuid.UUID, kind: str, url: str
) -> SignIn:
    """Take a pending sign-in's tokens for a connection being saved, and delete the pending sign-in."""
    pending = await get_pending(session, pending_id, started_by)
    sign_in = pending_sign_in(pending, box, kind=kind, url=url)
    await session.delete(pending)
    return sign_in


def seal_sign_in(box: SecretBox, sign_in: SignIn) -> bytes:
    """A sign-in, encrypted for ``connections.oauth``."""
    return _seal(box, sign_in)


async def sign_out(
    session: AsyncSession, box: SecretBox, connection_id: uuid.UUID, owner_id: uuid.UUID
) -> tuple[Connection, bool]:
    """Delete an owner's connection's tokens, asking the server to revoke them first; whether it did."""
    connection = await get_connection(session, connection_id, owner_id)
    sign_in = read_sign_in(connection, box)
    connection.oauth = None
    if sign_in is None or sign_in.revocation_endpoint is None:
        return connection, False
    from invana.backend.connectors.sources.tools import oauth  # noqa: PLC0415 - needs the mcp SDK

    client = sign_in.client.as_client()
    revoked = True
    for token, hint in ((sign_in.refresh_token, "refresh_token"), (sign_in.access_token, "access_token")):
        if token:
            try:
                revoked = await oauth.revoke(sign_in.revocation_endpoint, client, token, hint) and revoked
            except Exception as failure:  # the tokens are deleted either way
                log.info("oauth_revoke_failed", connection=connection.name, error=str(failure))
                revoked = False
    return connection, revoked


class StaticTokens:
    """An access token that cannot be renewed: unsaved settings checked with a pending sign-in."""

    def __init__(self, token: str) -> None:
        self._token = token

    async def token(self) -> str:
        """The token."""
        return self._token

    async def refresh(self, spent: str) -> str:
        """Nothing renews it."""
        raise SourceRefused("The server refused this sign-in; sign in again.")


class TokenSource:
    """The access token a saved connection sends, read from ``connections.oauth`` and refreshed there."""

    def __init__(self, database: Database, box: SecretBox, connection_id: uuid.UUID, owner_id: uuid.UUID) -> None:
        self.database = database
        self.box = box
        self.connection_id = connection_id
        self.owner_id = owner_id

    async def token(self) -> str:
        """The stored access token, refreshed first when under a minute remains."""
        async with self.database.session() as session:
            sign_in = _usable(read_sign_in(await get_connection(session, self.connection_id, self.owner_id), self.box))
        return await self.refresh(sign_in.access_token) if sign_in.expiring() else sign_in.access_token

    async def refresh(self, spent: str) -> str:
        """A new access token, unless another request already renewed ``spent``; a failure marks Sign in again."""
        from invana.backend.connectors.sources.tools import oauth  # noqa: PLC0415 - needs the mcp SDK

        refused: SourceRefused | None = None
        async with self.database.session() as session:
            connection = await session.get(Connection, self.connection_id, with_for_update=True)
            if connection is None:
                raise NotFound("No such connection.")
            sign_in = _usable(read_sign_in(connection, self.box))
            if sign_in.access_token != spent and not sign_in.expiring():
                return sign_in.access_token  # renewed while this request waited for the lock
            try:
                if sign_in.refresh_token is None:
                    raise SourceRefused("The server gave no refresh token.")
                tokens = await oauth.refresh(
                    sign_in.token_endpoint, sign_in.client.as_client(), sign_in.refresh_token, sign_in.resource
                )
            except (SourceRefused, ValidationFailed) as error:
                refused = SourceRefused(f"{connection.name} must sign in again: {error.detail}")
                connection.oauth = _seal(self.box, sign_in.model_copy(update={"failed": error.detail}))
            else:
                sign_in = sign_in.model_copy(
                    update={
                        "access_token": tokens.access_token,
                        "refresh_token": tokens.refresh_token or sign_in.refresh_token,
                        "expires_at": tokens.expires_at,
                        "scopes": tokens.scopes or sign_in.scopes,
                    }
                )
                connection.oauth = _seal(self.box, sign_in)
        if refused is not None:
            raise refused
        return sign_in.access_token


def _usable(sign_in: SignIn | None) -> SignIn:
    if sign_in is None:
        raise SourceRefused("This connection is not signed in; sign in on its Settings.")
    if sign_in.failed:
        raise SourceRefused(f"This connection must sign in again: {sign_in.failed}")
    return sign_in
