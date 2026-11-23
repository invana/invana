"""Route dependencies that require a signed-in caller.

A route that takes ``CurrentPrincipal`` needs any valid bearer credential; one
that takes ``ModellerPrincipal`` also needs the ``modeller`` or ``admin`` role,
and ``AdminPrincipal`` the ``admin`` role. A route with none is public::

    @router.get("/api/things")
    async def things(principal: CurrentPrincipal) -> list[Thing]: ...
"""

from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from invana.api.deps import DatabaseDep
from invana.backend.access.auth.chain import NOT_SIGNED_IN, AuthChain
from invana.backend.access.identity.models import Principal
from invana.backend.core.errors import NotAuthenticated, PermissionDenied

_bearer = HTTPBearer(auto_error=False, description="An access token or an API key (`inv_…`).")


async def current_principal(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    database: DatabaseDep,
) -> Principal:
    """Return who the request runs as, or raise ``NotAuthenticated``."""
    if credentials is None:
        raise NotAuthenticated(NOT_SIGNED_IN)
    chain: AuthChain = request.app.state.auth_chain
    async with database.session() as session:
        principal = await chain.authenticate(session, credentials.credentials)
    request.state.principal = principal
    return principal


CurrentPrincipal = Annotated[Principal, Depends(current_principal)]


async def admin_principal(principal: CurrentPrincipal) -> Principal:
    """Return the principal if they are an admin, or raise ``PermissionDenied``."""
    if not principal.is_admin:
        raise PermissionDenied("Only an admin may do this.")
    return principal


AdminPrincipal = Annotated[Principal, Depends(admin_principal)]


async def modeller_principal(principal: CurrentPrincipal) -> Principal:
    """Return the principal if they are a modeller or an admin, or raise ``PermissionDenied``."""
    if not principal.can_model:
        raise PermissionDenied("Only a modeller or an admin may do this.")
    return principal


ModellerPrincipal = Annotated[Principal, Depends(modeller_principal)]
