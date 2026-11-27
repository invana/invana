"""Route dependencies that require a signed-in caller.

A route that takes ``CurrentPrincipal`` needs any valid bearer credential, and
what the caller may do with a connection or a Graph is decided by owning it, and
``PlatformAdminPrincipal`` also needs the platform-admin flag; it is a dependency of
the operator's routes and nowhere else. A
user the operator gave a new password reaches only ``/api/auth/*`` until they
change it. A route with none is public::

    @router.get("/api/things")
    async def things(principal: CurrentPrincipal) -> list[Thing]: ...
"""

from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from invana.api.deps import DatabaseDep
from invana.backend.access.auth.chain import NOT_SIGNED_IN, AuthChain
from invana.backend.access.identity.models import Principal
from invana.backend.core.errors import NotAuthenticated, PasswordChangeRequired, PermissionDenied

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
    if principal.must_change_password and not request.url.path.startswith("/api/auth/"):
        raise PasswordChangeRequired("Change your password to continue.")
    return principal


CurrentPrincipal = Annotated[Principal, Depends(current_principal)]


async def platform_admin_principal(principal: CurrentPrincipal) -> Principal:
    """Return the principal if they are a platform admin, or raise ``PermissionDenied``."""
    if not principal.is_platform_admin:
        raise PermissionDenied("Only a platform admin may do this.")
    return principal


PlatformAdminPrincipal = Annotated[Principal, Depends(platform_admin_principal)]
