"""``invana migrate``: bring the app database to the newest revision."""

import typer

from invana.backend.core.config import get_settings
from invana.backend.core.logging import configure_logging
from invana.backend.core.migrations import upgrade_to_head


def migrate() -> None:
    """Apply every database migration that has not run yet."""
    settings = get_settings()
    configure_logging(settings)
    upgrade_to_head(settings)
    typer.echo("The database is at the newest revision.")
