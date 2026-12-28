"""Running a command as the signed-in user, in process, through the backend the API calls.

The credential is ``--token``, else ``INVANA_TOKEN``, else the key ``invana login``
saved; it goes through the same ``AuthChain`` as a request, so roles and each
connection's tool switches apply exactly as over the API::

    @loads.command("list")
    def list_(graph: str, token: TokenOption = None) -> None:
        found = signed_in(token, lambda acting: list_loads(acting.session, ...))

The saved key lives in ``credentials`` in the user's config directory
(``%APPDATA%\\invana`` on Windows, ``$XDG_CONFIG_HOME/invana`` or ``~/.config/invana``
elsewhere), readable only by that user.
"""

import asyncio
import json
import os
import socket
import sys
import uuid
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Annotated, Any

import typer
from pydantic import BaseModel

from invana.backend.access.auth.api_key import ApiKeyAuth
from invana.backend.access.auth.chain import AuthChain
from invana.backend.access.auth.jwt import JWTAuth
from invana.backend.access.record.recorder import AccessContext, AccessRecorder
from invana.backend.connectors.guard import CallRecord
from invana.backend.connectors.pool import ConnectorPool
from invana.backend.core.config import Settings, get_settings
from invana.backend.core.db import Database
from invana.backend.core.errors import InvanaError, NotAuthenticated
from invana.backend.core.logging import configure_logging
from invana.backend.core.secrets import SecretBox
from invana.backend.graphdata.run import Acting, stop_loads

TokenOption = Annotated[
    str | None,
    typer.Option("--token", envvar="INVANA_TOKEN", help="An API key or access token; else the saved login."),
]
JsonOption = Annotated[bool, typer.Option("--json", help="Print the result as JSON.")]


class Saved(BaseModel):
    """What ``invana login`` keeps: the key, its id to revoke it by, and whose it is."""

    key: str
    key_id: uuid.UUID
    username: str


def credentials_path() -> Path:
    """Where the saved login is kept for this OS user."""
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "invana" / "credentials"


def saved() -> Saved | None:
    """The saved login, or ``None``."""
    path = credentials_path()
    return Saved.model_validate_json(path.read_text()) if path.exists() else None


def save(login: Saved) -> None:
    """Keep ``login``, readable only by this user."""
    path = credentials_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(login.model_dump_json())
    path.chmod(0o600)


def forget() -> None:
    """Delete the saved login."""
    credentials_path().unlink(missing_ok=True)


def key_name() -> str:
    """The name of the key ``invana login`` makes on this machine."""
    return f"cli · {socket.gethostname()}"


def context(command: str) -> AccessContext:
    """The access record's view of one CLI command."""
    return AccessContext(method="CLI", path=command, request_id=str(uuid.uuid4()), user_agent="invana-cli")


def fail(error: InvanaError) -> typer.Exit:
    """Print ``error`` and exit 1."""
    typer.echo(error.detail, err=True)
    return typer.Exit(1)


def run_in_database[T](work: Callable[[Settings, Database], Awaitable[T]]) -> T:
    """Run ``work`` with the settings and a database, closing it after; ``InvanaError`` exits 1."""
    settings = get_settings()
    configure_logging(settings)

    async def run() -> T:
        database = Database(settings)
        try:
            return await work(settings, database)
        finally:
            await database.dispose()

    try:
        return asyncio.run(run())
    except InvanaError as error:
        raise fail(error) from error


def signed_in[T](token: str | None, work: Callable[[Acting], Awaitable[T]], command: str = "invana") -> T:
    """Run ``work`` as the user ``token`` (or the saved login) names, in one session.

    Loads it started and is still writing when it ends, or on Ctrl-C, are stopped first, each ending
    ``failed`` (``interrupted``), before the pool and the database close.
    """
    credential = token or (found.key if (found := saved()) else None)

    async def work_in(settings: Settings, database: Database) -> T:
        if credential is None:
            raise NotAuthenticated("Not signed in: run `invana login`, or pass --token or INVANA_TOKEN.")
        chain = AuthChain([ApiKeyAuth(), JWTAuth(settings)])
        async with database.session() as session:
            principal = await chain.authenticate(session, credential)
        pool = ConnectorPool(SecretBox(settings.encryption_key), database, settings)
        record = CallRecord(AccessRecorder(database), context(command))
        try:
            async with database.session() as session:
                return await work(Acting(session, pool, principal, settings, record))
        finally:
            await stop_loads()
            await pool.close_all()

    return run_in_database(work_in)


def printed(value: Any, as_json: bool) -> bool:
    """Print ``value`` as JSON when asked; whether it was."""
    if as_json:
        if isinstance(value, BaseModel):
            typer.echo(value.model_dump_json(indent=2))
        else:
            typer.echo(json.dumps([v.model_dump(mode="json") for v in value], indent=2, default=str))
    return as_json


def table(rows: list[list[Any]], header: list[str]) -> None:
    """Print ``rows`` as aligned columns under ``header``."""
    cells = [[str(c) for c in header], *[["" if c is None else str(c) for c in r] for r in rows]]
    widths = [max(len(r[i]) for r in cells) for i in range(len(header))]
    for r in cells:
        typer.echo("  ".join(c.ljust(w) for c, w in zip(r, widths, strict=True)).rstrip())
