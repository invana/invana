"""The ``invana`` Typer app.

Run ``invana --help`` to list the commands. Each command lives in its own module
under ``invana.cli.commands`` and is registered here, so this file only wires
them together.
"""

import typer

from invana import __version__
from invana.cli.commands.migrate import migrate
from invana.cli.commands.serve import serve
from invana.cli.commands.users import users

app = typer.Typer(name="invana", help="Invana command line.", no_args_is_help=True)
app.command()(serve)
app.command()(migrate)
app.add_typer(users, name="users")


@app.command()
def version() -> None:
    """Print the installed Invana version."""
    typer.echo(__version__)
