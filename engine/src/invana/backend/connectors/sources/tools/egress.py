"""Refuse to call addresses inside the host's own networks.

An app's URL is typed by an admin and then called by the engine from inside the
customer's network, so a URL could reach a database or a metadata service that
was never meant to be exposed. Every address a host resolves to must be public,
or listed in ``INVANA_EGRESS_ALLOW`` (comma-separated hosts or CIDRs; empty by
default). ``check_egress`` says so before anything is sent::

    await check_egress("https://api.githubcopilot.com/mcp/")   # passes
    await check_egress("http://169.254.169.254/latest/")        # ValidationFailed

A name can resolve to something else a moment later, so the connection itself is
made only to an address that was checked: ``guarded`` for an HTTP client,
``connect`` for a plain socket::

    async with guarded(httpx2.AsyncClient(timeout=10)) as client:
        await client.get(url)                                   # ValidationFailed when it is inside
    sock = connect("smtp.example.com", 587, timeout=15)

A request sent through a proxy set in the environment is connected, and its name
looked up, by the proxy: only ``check_egress`` holds for it.
"""

import asyncio
import ipaddress
import socket
import time
from collections.abc import Iterable
from typing import Any
from urllib.parse import urlsplit

import httpcore2
import httpx2

from invana.backend.core.config import egress_allow
from invana.backend.core.errors import ValidationFailed

ALLOW_VARIABLE = "INVANA_EGRESS_ALLOW"

type Address = ipaddress.IPv4Address | ipaddress.IPv6Address


def _name(host: str) -> str:
    """``host`` as it is looked up: lower case, and an international name in its ASCII form."""
    try:
        return host.encode("idna").decode().lower()
    except UnicodeError:
        return host.lower()


def _allowed() -> tuple[set[str], list[ipaddress.IPv4Network | ipaddress.IPv6Network]]:
    hosts: set[str] = set()
    networks = []
    for entry in filter(None, (e.strip() for e in egress_allow().split(","))):
        try:
            networks.append(ipaddress.ip_network(entry, strict=False))
        except ValueError:
            hosts.add(_name(entry))
    return hosts, networks


def _internal(address: Address) -> bool:
    return not address.is_global or address.is_multicast


def _checked(host: str, found: Iterable[tuple[Any, ...]]) -> list[str]:
    """The addresses ``getaddrinfo`` found for ``host``; ``ValidationFailed`` when one is internal and not allowed."""
    addresses = list(dict.fromkeys(str(sockaddr[0]) for *_, sockaddr in found))
    hosts, networks = _allowed()
    if _name(host) in hosts:
        return addresses
    for address in map(ipaddress.ip_address, addresses):
        if _internal(address) and not any(address in network for network in networks):
            raise ValidationFailed(
                f"{host} resolves to {address}, inside this host's networks; add it to {ALLOW_VARIABLE} to allow it."
            )
    return addresses


async def check_egress(url: str) -> None:
    """Refuse ``url`` when its host is internal and not allowed; ``ValidationFailed`` says why."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https", "smtp", "imap") or not parts.hostname:
        raise ValidationFailed(
            f"{url!r} is not a URL this connector can reach (http, https, smtp or imap, with a host)."
        )
    host = parts.hostname.lower()
    try:
        found = await asyncio.get_running_loop().getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except socket.gaierror:
        return  # an unknown name connects nowhere; the connect reports it
    _checked(host, found)


def connect(host: str, port: int, timeout: float) -> socket.socket:
    """A TCP connection to ``host``, looked up once and made to an address that was checked."""
    addresses = _checked(host, socket.getaddrinfo(host, port, type=socket.SOCK_STREAM))
    failure: OSError | None = None
    for address in addresses:
        try:
            return socket.create_connection((address, port), timeout)
        except OSError as error:
            failure = error
    raise failure or OSError(f"{host} has no address")


class _GuardedBackend(httpcore2.AsyncNetworkBackend):
    """Opens an HTTP client's connections, each to an address of the host that was checked."""

    def __init__(self, inner: httpcore2.AsyncNetworkBackend) -> None:
        self._inner = inner

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Iterable[Any] | None = None,
    ) -> httpcore2.AsyncNetworkStream:
        """Connect to the first address that answers; ``timeout`` is shared between the lookup and the addresses."""
        ends = None if timeout is None else time.monotonic() + timeout
        try:
            async with asyncio.timeout(timeout):
                found = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except TimeoutError as error:
            raise httpcore2.ConnectTimeout(f"looking up {host} took too long") from error
        except OSError as error:
            raise httpcore2.ConnectError(str(error)) from error
        addresses = _checked(host, found)
        failure: Exception | None = None
        for tried, address in enumerate(addresses):
            share = None if ends is None else max(ends - time.monotonic(), 0) / (len(addresses) - tried)
            try:
                return await self._inner.connect_tcp(address, port, share, local_address, socket_options)
            except (httpcore2.ConnectError, httpcore2.ConnectTimeout) as error:
                failure = error
        raise failure or httpcore2.ConnectError(f"{host} has no address")

    async def sleep(self, seconds: float) -> None:
        await self._inner.sleep(seconds)


def guarded[C: httpx2.AsyncClient](client: C) -> C:
    """``client``, connecting only to addresses that were checked; its other settings and its proxies are kept.

    httpx2 has no public way to change how an existing client connects. Were these attributes to be
    renamed, reading them here fails, so a client is never handed back unguarded.
    """
    pool = client._transport._pool  # type: ignore[attr-defined]
    pool._network_backend = _GuardedBackend(pool._network_backend)
    return client
