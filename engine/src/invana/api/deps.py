"""FastAPI dependencies shared by every router."""

from typing import Annotated

from fastapi import Depends, Request

from invana.backend.access.record.recorder import AccessContext, AccessRecorder
from invana.backend.connectors.guard import CallRecord
from invana.backend.core.config import Settings
from invana.backend.core.db import Database


def get_database(request: Request) -> Database:
    """Return the app's ``Database``, created by ``create_app``."""
    return request.app.state.database


def get_app_settings(request: Request) -> Settings:
    """Return the settings the app was built with."""
    return request.app.state.settings


def get_recorder(request: Request) -> AccessRecorder:
    """Return the app's ``AccessRecorder``."""
    return request.app.state.access_recorder


def access_context(request: Request) -> AccessContext:
    """Describe the request for the access record."""
    return AccessContext(
        method=request.method,
        path=request.url.path,
        request_id=request.state.request_id,
        ip=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
    )


def call_record(request: Request) -> CallRecord:
    """Where the guard writes this request's tool calls."""
    return CallRecord(get_recorder(request), access_context(request))


def mark_recorded(request: Request) -> None:
    """Tell the error handler this request's event is already in the access record."""
    request.state.access_recorded = True


DatabaseDep = Annotated[Database, Depends(get_database)]
SettingsDep = Annotated[Settings, Depends(get_app_settings)]
RecorderDep = Annotated[AccessRecorder, Depends(get_recorder)]
AccessContextDep = Annotated[AccessContext, Depends(access_context)]
