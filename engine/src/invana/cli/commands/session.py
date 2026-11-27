"""``invana login``, ``logout`` and ``whoami``: who the command line runs as.

``login`` checks the username and password as sign-in does and saves an API key
named ``cli · <hostname>``, replacing that machine's earlier one; ``logout``
revokes it and deletes the file::

    invana login --username ravi
    invana whoami          # ravi (admin) · inv_AbCd
    invana logout
"""

import typer
from sqlalchemy import select

from invana.backend.access.auth.api_key import ApiKey, create_api_key, revoke_api_key
from invana.backend.access.identity.users import authenticate
from invana.backend.access.record.recorder import AccessAction, AccessRecorder
from invana.backend.core.config import Settings
from invana.backend.core.db import Database, utcnow
from invana.backend.core.errors import NotAuthenticated
from invana.backend.graphdata.run import Acting
from invana.cli.signed_in import (
    Saved,
    TokenOption,
    context,
    credentials_path,
    forget,
    key_name,
    run_in_database,
    save,
    saved,
    signed_in,
)


def login(
    username: str = typer.Option(..., prompt=True, help="Prompted if omitted."),
    password: str = typer.Option(..., prompt=True, hide_input=True, help="Prompted if omitted; never echoed."),
) -> None:
    """Sign in and save a key, so later commands run as you."""

    async def work(_: Settings, database: Database) -> Saved:
        recorder, ctx = AccessRecorder(database), context("invana login")
        try:
            async with database.session() as session:
                user = await authenticate(session, username.strip().lower(), password)
                name = key_name()
                for old in await session.scalars(
                    select(ApiKey).where(ApiKey.user_id == user.id, ApiKey.name == name, ApiKey.revoked_at.is_(None))
                ):
                    old.revoked_at = utcnow()  # this machine's earlier login
                await session.flush()
                new = await create_api_key(session, user.id, name)
        except NotAuthenticated:
            await recorder.record(AccessAction.SIGN_IN_FAILED, ctx, status=401, username=username, refused=True)
            raise
        await recorder.record(
            AccessAction.SIGN_IN, ctx, status=200, user_id=user.id, username=user.username, via="password"
        )
        await recorder.record(
            AccessAction.API_KEY_CREATED,
            ctx,
            status=201,
            user_id=user.id,
            username=user.username,
            via="password",
            detail={"name": new.api_key.name, "prefix": new.api_key.prefix},
        )
        return Saved(key=new.key, key_id=new.api_key.id, username=user.username)

    found = run_in_database(work)
    save(found)
    typer.echo(f"Signed in as {found.username}; key saved to {credentials_path()}.")


def logout() -> None:
    """Revoke the saved key and delete it."""
    found = saved()
    if found is None:
        typer.echo("Not signed in.")
        return

    async def work(_: Settings, database: Database) -> None:
        async with database.session() as session:
            key = await session.get(ApiKey, found.key_id)
            if key is None or key.revoked_at is not None:
                return
            await revoke_api_key(session, key.user_id, key.id)
        await AccessRecorder(database).record(
            AccessAction.API_KEY_REVOKED,
            context("invana logout"),
            status=204,
            user_id=key.user_id,
            username=found.username,
            via="api_key",
            detail={"name": key.name, "prefix": key.prefix},
        )

    run_in_database(work)
    forget()
    typer.echo(f"Signed out {found.username}.")


def whoami(token: TokenOption = None) -> None:
    """The user, whether they are a platform admin, and the credential the command line runs as."""

    async def work(acting: Acting) -> str:
        principal = acting.principal
        shown = (token or (found.key if (found := saved()) else ""))[:8]
        admin = " (platform admin)" if principal.is_platform_admin else ""
        return f"{principal.username}{admin} · {principal.via} {shown}"

    typer.echo(signed_in(token, work, "invana whoami"))
