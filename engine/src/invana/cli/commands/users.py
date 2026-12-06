"""``invana users``: the operator creates users, sets passwords and switches users on or off.

These commands act on the database directly, so they need the shell and the
database URL of the install, and no sign-in. A user the operator gave a
password changes it at their next sign-in. Each command is a ``user_changed``
event with no user as actor and ``operator`` true::

    invana users create --username ravi --email ravi@example.com --no-require-password-change
    invana users set-password --username ravi
    invana users set-active --username ravi --off

The password is prompted for twice and never echoed; ``--password`` is accepted
for scripts.
"""

from typing import Any

import typer

from invana.api.app import extended_services
from invana.backend.access.identity.users import create_user, set_active, set_password
from invana.backend.access.record.recorder import AccessRecorder, record_user_changed
from invana.backend.core.config import Settings
from invana.backend.core.db import Database
from invana.cli.signed_in import context, run_in_database

users = typer.Typer(help="Manage users.", no_args_is_help=True)

PasswordOption = typer.Option(..., prompt=True, confirmation_prompt=True, hide_input=True, help="Prompted if omitted.")


async def _record(database: Database, command: str, username: str, detail: dict[str, Any]) -> None:
    await record_user_changed(AccessRecorder(database), context(command), username, detail)


@users.command("create")
def create(
    username: str = typer.Option(..., help="Lowercase letters, digits, '_', '.' or '-'."),
    email: str = typer.Option(...),
    password: str = PasswordOption,
    display_name: str | None = typer.Option(None, help="Defaults to the username."),
    require_password_change: bool = typer.Option(
        True,
        "--require-password-change/--no-require-password-change",
        help="Make them choose their own password at first sign-in. Turn it off only when the password stays with you.",
    ),
) -> None:
    """Create a user, who changes the password at their first sign-in unless --no-require-password-change."""

    async def work(_: Settings, database: Database) -> str:
        async with database.session() as session:
            user = await create_user(
                session,
                username=username,
                email=email,
                password=password,
                display_name=display_name,
                must_change_password=require_password_change,
            )
        await _record(
            database,
            "invana users create",
            user.username,
            {"before": None, "after": {"email": user.email}},
        )
        return user.username

    typer.echo(f"Created {run_in_database(work)}.")


@users.command("set-password")
def set_user_password(
    username: str = typer.Option(...),
    password: str = PasswordOption,
) -> None:
    """Replace a user's password; they change it at their next sign-in."""

    async def work(_: Settings, database: Database) -> None:
        async with database.session() as session:
            await set_password(session, username, password)
        await _record(database, "invana users set-password", username.strip().lower(), {"password_set": True})

    run_in_database(work)
    typer.echo(f"Password set for {username.strip().lower()}.")


@users.command("set-active")
def set_user_active(
    username: str = typer.Option(...),
    on: bool = typer.Option(..., "--on/--off", help="Switch the user on or off; off ends their sign-ins and keys."),
) -> None:
    """Switch a user on or off; an installed extension's user hook may refuse switching one off."""

    async def work(settings: Settings, database: Database) -> str:
        hooks = extended_services(settings, database).user_hooks
        async with database.session() as session:
            user = await set_active(session, username, on, hooks)
        await _record(
            database,
            "invana users set-active",
            user.username,
            {"before": {"is_active": not on}, "after": {"is_active": on}},
        )
        return user.username

    name = run_in_database(work)
    typer.echo(f"{name} is now {'on' if on else 'off'}.")
