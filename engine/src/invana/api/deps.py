"""FastAPI dependencies shared by every router."""

from typing import Annotated

from fastapi import Depends, Request

from invana.backend.core.db import Database


def get_database(request: Request) -> Database:
    """Return the app's ``Database``, created by ``create_app``."""
    return request.app.state.database


DatabaseDep = Annotated[Database, Depends(get_database)]
