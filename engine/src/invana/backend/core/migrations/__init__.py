"""Alembic migrations for the app database, shipped inside the package.

``invana migrate`` calls ``upgrade_to_head``. Developers create revisions with
``make engine-migration msg="…"``, which runs Alembic with ``engine/alembic.ini``
pointed at this folder. Revision files are named
``YYYYMMDD_HHMM_<slug>.py`` and every one is reviewed before it is committed.
"""

from pathlib import Path

from alembic import command
from alembic.config import Config

from invana.backend.core.config import Settings

FILE_TEMPLATE = "%%(year)d%%(month).2d%%(day).2d_%%(hour).2d%%(minute).2d_%%(slug)s"


def alembic_config(settings: Settings) -> Config:
    """Build the Alembic configuration for ``settings.database_url``, with no ini file."""
    config = Config()
    config.set_main_option("script_location", str(Path(__file__).parent))
    config.set_main_option("file_template", FILE_TEMPLATE)
    config.set_main_option("sqlalchemy.url", settings.database_url.replace("%", "%%"))
    return config


def upgrade_to_head(settings: Settings) -> None:
    """Apply every revision the database has not seen yet."""
    command.upgrade(alembic_config(settings), "head")
