"""The ``invana`` Typer app.

Run ``invana --help`` to list the commands. Each command lives in its own module
under ``invana.cli.commands`` and is registered here, so this file only wires
them together.
"""

import typer

from invana import __version__
from invana.backend import models  # noqa: F401 - the whole schema, so a foreign key finds its table
from invana.cli.commands.loads import loads
from invana.cli.commands.migrate import migrate
from invana.cli.commands.records import records
from invana.cli.commands.serve import serve
from invana.cli.commands.session import login, logout, whoami
from invana.cli.commands.users import users

app = typer.Typer(name="invana", help="Invana command line.", no_args_is_help=True)
app.command()(serve)
app.command()(migrate)
app.add_typer(users, name="users")
app.command()(login)
app.command()(logout)
app.command()(whoami)
app.add_typer(loads, name="loads")
app.add_typer(records, name="records")


@app.command()
def version() -> None:
    """Print the installed Invana version."""
    typer.echo(__version__)
