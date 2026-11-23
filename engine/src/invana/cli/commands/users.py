"""``invana users``: create users, set their passwords and roles from the command line.

This is how the first admin is made::

    invana users create --username ravi --email ravi@example.com --role admin
    invana users set-role --username ada --role modeller

The password is prompted for twice and never echoed; ``--password`` is accepted
for scripts.
"""

import asyncio
from collections.abc import Awaitable, Callable

import typer
from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.access.identity.users import create_user, set_password, set_role
from invana.backend.access.roles import Role
from invana.backend.core.config import get_settings
from invana.backend.core.db import Database
from invana.backend.core.errors import InvanaError
from invana.backend.core.logging import configure_logging

users = typer.Typer(help="Manage users.", no_args_is_help=True)

PasswordOption = typer.Option(..., prompt=True, confirmation_prompt=True, hide_input=True, help="Prompted if omitted.")


def _run[T](work: Callable[[AsyncSession], Awaitable[T]]) -> T:
    """Run ``work`` in one committed session, turning ``InvanaError`` into a clean exit."""
    settings = get_settings()
    configure_logging(settings)

    async def run() -> T:
        database = Database(settings)
        try:
            async with database.session() as session:
                return await work(session)
        finally:
            await database.dispose()

    try:
        return asyncio.run(run())
    except InvanaError as error:
        typer.echo(error.detail, err=True)
        raise typer.Exit(1) from error


@users.command("create")
def create(
    username: str = typer.Option(..., help="Lowercase letters, digits, '_', '.' or '-'."),
    email: str = typer.Option(...),
    password: str = PasswordOption,
    display_name: str | None = typer.Option(None, help="Defaults to the username."),
    role: Role = typer.Option(Role.ANALYST, help="analyst, modeller or admin."),
) -> None:
    """Create a user."""
    user = _run(
        lambda session: create_user(
            session, username=username, email=email, password=password, display_name=display_name, role=role
        )
    )
    typer.echo(f"Created {user.role.value} {user.username}.")


@users.command("set-password")
def set_user_password(
    username: str = typer.Option(...),
    password: str = PasswordOption,
) -> None:
    """Replace a user's password."""
    _run(lambda session: set_password(session, username, password))
    typer.echo(f"Password set for {username.strip().lower()}.")


@users.command("set-role")
def set_user_role(
    username: str = typer.Option(...),
    role: Role = typer.Option(..., help="analyst, modeller or admin."),
) -> None:
    """Change a user's role; it takes effect on their next request."""
    user = _run(lambda session: set_role(session, username, role))
    typer.echo(f"{user.username} is now {user.role.value}.")
