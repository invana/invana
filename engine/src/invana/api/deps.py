"""FastAPI dependencies shared by every router."""

from typing import Annotated

from fastapi import Depends, Request

from invana.backend.core.config import Settings
from invana.backend.core.db import Database


def get_database(request: Request) -> Database:
    """Return the app's ``Database``, created by ``create_app``."""
    return request.app.state.database


def get_app_settings(request: Request) -> Settings:
    """Return the settings the app was built with."""
    return request.app.state.settings


DatabaseDep = Annotated[Database, Depends(get_database)]
SettingsDep = Annotated[Settings, Depends(get_app_settings)]
