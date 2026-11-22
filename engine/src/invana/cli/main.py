"""The ``invana`` Typer app.

Run ``invana --help`` to list the commands. Each command group lives in its own
module and is added here, so this file only wires them together.
"""

import typer

from invana import __version__

app = typer.Typer(name="invana", help="Invana command line.", no_args_is_help=True)


@app.callback()
def main() -> None:
    """Invana command line."""


@app.command()
def version() -> None:
    """Print the installed Invana version."""
    typer.echo(__version__)
