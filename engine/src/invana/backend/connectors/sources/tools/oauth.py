"""The OAuth client an MCP connection signs in with, as the MCP authorization spec describes.

Discovery (RFC 9728, RFC 8414), client registration (RFC 7591), PKCE (S256), the
code exchange, refresh and revocation (RFC 7009), over ``httpx2``, with the SDK's
metadata models. Every URL passes ``check_egress`` before it is used. Nothing here
waits for a browser: the engine starts a sign-in and finishes it when the
authorization server sends the admin back to the callback::

    found = await discover("https://mcp.example.com/mcp")      # 401 → metadata → endpoints
    client = await register(found, redirect_uri)                 # when it offers registration
    verifier, challenge = pkce()
    url = authorize_url(found, client, redirect_uri, state, challenge)
    tokens = await exchange(found.token_endpoint, client, code, verifier, redirect_uri, found.resource)

Needs the ``mcp`` SDK (``invana[mcp]``); import it only where a sign-in happens.
A server that offers no OAuth is ``ValidationFailed``; one that refuses a request
is ``SourceRefused``; one that does not answer is ``SourceUnavailable``.
"""

import base64
import hashlib
import json
import secrets
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote, urlencode, urlsplit

import httpx2
from mcp.client.auth.utils import (
    build_oauth_authorization_server_metadata_discovery_urls,
    build_protected_resource_metadata_discovery_urls,
    extract_resource_metadata_from_www_auth,
    extract_scope_from_www_auth,
    get_client_metadata_scopes,
    handle_auth_metadata_response,
    handle_protected_resource_response,
)
from mcp.shared.auth import OAuthClientInformationFull, OAuthMetadata, OAuthToken, ProtectedResourceMetadata
from pydantic import ValidationError

from invana.backend.connectors.sources.tools.egress import check_egress, guarded
from invana.backend.core.errors import SourceRefused, SourceUnavailable, ValidationFailed

TIMEOUT = 30.0  # seconds, for any one request
GRANTS = ["authorization_code", "refresh_token"]
PROBE = {
    "jsonrpc": "2.0",
    "id": 0,
    "method": "initialize",
    "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "invana", "version": "0"}},
}


@dataclass(frozen=True)
class Discovery:
    """What a server's metadata says: the resource, its authorization server's endpoints, and the scope to ask."""

    resource: str  # the RFC 8707 resource indicator
    issuer: str
    authorization_endpoint: str
    token_endpoint: str
    registration_endpoint: str | None
    revocation_endpoint: str | None
    scope: str | None


@dataclass(frozen=True)
class Client:
    """Invana's client at one authorization server."""

    client_id: str
    client_secret: str | None
    auth_method: str  # client_secret_post · client_secret_basic · none


@dataclass(frozen=True)
class Tokens:
    """What a token endpoint answered."""

    access_token: str
    refresh_token: str | None
    expires_at: float | None  # epoch seconds
    scopes: list[str]
    account: str | None  # from an OpenID id_token, when one came


def _http() -> httpx2.AsyncClient:
    return guarded(httpx2.AsyncClient(timeout=httpx2.Timeout(TIMEOUT), follow_redirects=False))


def _host(url: str) -> str:
    return urlsplit(url).hostname or url


async def _send(http: httpx2.AsyncClient, request: httpx2.Request) -> httpx2.Response:
    await check_egress(str(request.url))
    try:
        return await http.send(request)
    except (httpx2.TransportError, OSError) as error:
        raise SourceUnavailable(f"{_host(str(request.url))} did not answer: {error or type(error).__name__}") from error


async def _resource_metadata(http: httpx2.AsyncClient, url: str) -> tuple[ProtectedResourceMetadata, str | None]:
    probe = await _send(
        http,
        http.build_request("POST", url, json=PROBE, headers={"Accept": "application/json, text/event-stream"}),
    )
    if probe.status_code != 401:
        raise ValidationFailed(
            f"{url} answered {probe.status_code} without asking to sign in: it offers no OAuth, "
            "and Invana signs in to MCP servers with OAuth only."
        )
    hinted = extract_resource_metadata_from_www_auth(probe)
    for candidate in build_protected_resource_metadata_discovery_urls(hinted, url):
        found = await handle_protected_resource_response(await _send(http, http.build_request("GET", candidate)))
        if found is not None:
            return found, extract_scope_from_www_auth(probe)
    raise ValidationFailed(f"{url} publishes no OAuth protected-resource metadata, so it offers no OAuth.")


async def _server_metadata(http: httpx2.AsyncClient, issuer: str, url: str) -> OAuthMetadata:
    for candidate in build_oauth_authorization_server_metadata_discovery_urls(issuer, url):
        keep_trying, found = await handle_auth_metadata_response(
            await _send(http, http.build_request("GET", candidate))
        )
        if found is not None:
            return found
        if not keep_trying:
            break
    raise ValidationFailed(f"The authorization server {issuer} publishes no OAuth metadata.")


async def discover(url: str) -> Discovery:
    """Find the server's authorization server and its endpoints; ``ValidationFailed`` when it offers no OAuth."""
    async with _http() as http:
        resource, hinted_scope = await _resource_metadata(http, url)
        metadata = await _server_metadata(http, str(resource.authorization_servers[0]), url)
    endpoints = [metadata.authorization_endpoint, metadata.token_endpoint]
    endpoints += [e for e in (metadata.registration_endpoint, metadata.revocation_endpoint) if e]
    for endpoint in endpoints:
        await check_egress(str(endpoint))
    return Discovery(
        resource=str(resource.resource),
        issuer=str(metadata.issuer),
        authorization_endpoint=str(metadata.authorization_endpoint),
        token_endpoint=str(metadata.token_endpoint),
        registration_endpoint=str(metadata.registration_endpoint) if metadata.registration_endpoint else None,
        revocation_endpoint=str(metadata.revocation_endpoint) if metadata.revocation_endpoint else None,
        scope=get_client_metadata_scopes(hinted_scope, resource, metadata, GRANTS),
    )


async def register(found: Discovery, redirect_uri: str) -> Client:
    """Register Invana at the authorization server (RFC 7591); needs its ``registration_endpoint``."""
    if found.registration_endpoint is None:
        raise ValidationFailed(f"{found.issuer} takes no client registration; give a client ID and secret.")
    body = {
        "client_name": "Invana",
        "redirect_uris": [redirect_uri],
        "grant_types": GRANTS,
        "response_types": ["code"],
        "token_endpoint_auth_method": "client_secret_post",
    }
    if found.scope:
        body["scope"] = found.scope
    async with _http() as http:
        response = await _send(http, http.build_request("POST", found.registration_endpoint, json=body))
    if response.status_code not in (200, 201):
        raise SourceRefused(f"{_host(found.issuer)} refused to register Invana: {_problem(response)}")
    try:
        info = OAuthClientInformationFull.model_validate_json(response.content)
    except ValidationError as error:
        raise SourceRefused(f"{_host(found.issuer)} answered a registration Invana cannot read.") from error
    return Client(info.client_id or "", info.client_secret, info.token_endpoint_auth_method or "client_secret_post")


def pkce() -> tuple[str, str]:
    """A PKCE verifier and its S256 challenge."""
    verifier = secrets.token_urlsafe(64)
    digest = hashlib.sha256(verifier.encode()).digest()
    return verifier, base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


def new_state() -> str:
    """A single-use ``state``: 32 random bytes."""
    return secrets.token_urlsafe(32)


def authorize_url(found: Discovery, client: Client, redirect_uri: str, state: str, challenge: str) -> str:
    """The URL the admin's browser opens to sign in and allow Invana."""
    query = {
        "response_type": "code",
        "client_id": client.client_id,
        "redirect_uri": redirect_uri,
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "resource": found.resource,
    }
    if found.scope:
        query["scope"] = found.scope
    separator = "&" if "?" in found.authorization_endpoint else "?"
    return f"{found.authorization_endpoint}{separator}{urlencode(query)}"


def _problem(response: httpx2.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        return f"{response.status_code} {response.reason_phrase}"
    if isinstance(body, dict) and body.get("error"):
        return " — ".join(str(body[k]) for k in ("error", "error_description") if body.get(k))
    return f"{response.status_code} {response.reason_phrase}"


def _account(id_token: object) -> str | None:
    """The account an OpenID ``id_token`` names; it came straight from the token endpoint, over TLS."""
    if not isinstance(id_token, str) or id_token.count(".") != 2:
        return None
    payload = id_token.split(".")[1]
    try:
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except ValueError:
        return None
    return next((str(claims[k]) for k in ("email", "preferred_username", "name") if claims.get(k)), None)


async def _token_request(endpoint: str, client: Client, form: dict[str, str]) -> Tokens:
    form = {**form, "client_id": client.client_id}
    headers = {"Accept": "application/json"}
    if client.auth_method == "client_secret_basic" and client.client_secret:
        pair = f"{quote(client.client_id, safe='')}:{quote(client.client_secret, safe='')}"
        headers["Authorization"] = f"Basic {base64.b64encode(pair.encode()).decode()}"
    elif client.client_secret:
        form["client_secret"] = client.client_secret
    async with _http() as http:
        response = await _send(http, http.build_request("POST", endpoint, data=form, headers=headers))
    if response.status_code != 200:
        raise SourceRefused(f"{_host(endpoint)} refused the token request: {_problem(response)}")
    try:
        raw: dict[str, Any] = response.json()
        token = OAuthToken.model_validate(raw)
    except (ValueError, ValidationError) as error:
        raise SourceRefused(f"{_host(endpoint)} answered a token Invana cannot read.") from error
    return Tokens(
        access_token=token.access_token,
        refresh_token=token.refresh_token,
        expires_at=time.time() + token.expires_in if token.expires_in else None,
        scopes=(token.scope or "").split(),
        account=_account(raw.get("id_token")),
    )


async def exchange(
    token_endpoint: str, client: Client, code: str, verifier: str, redirect_uri: str, resource: str
) -> Tokens:
    """Trade an authorization code and its PKCE verifier for tokens."""
    return await _token_request(
        token_endpoint,
        client,
        {
            "grant_type": "authorization_code",
            "code": code,
            "code_verifier": verifier,
            "redirect_uri": redirect_uri,
            "resource": resource,
        },
    )


async def refresh(token_endpoint: str, client: Client, refresh_token: str, resource: str) -> Tokens:
    """New tokens for a refresh token; the server may rotate the refresh token too."""
    return await _token_request(
        token_endpoint, client, {"grant_type": "refresh_token", "refresh_token": refresh_token, "resource": resource}
    )


async def revoke(revocation_endpoint: str, client: Client, token: str, hint: str) -> bool:
    """Ask the server to revoke ``token`` (RFC 7009); whether it said yes."""
    form = {"token": token, "token_type_hint": hint, "client_id": client.client_id}
    if client.client_secret:
        form["client_secret"] = client.client_secret
    async with _http() as http:
        response = await _send(http, http.build_request("POST", revocation_endpoint, data=form))
    return response.status_code == 200
