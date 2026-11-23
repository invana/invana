"""``check_egress``: refuse to call addresses inside the host's own networks.

An app's URL is typed by an admin and then called by the engine from inside the
customer's network, so a URL could reach a database or a metadata service that
was never meant to be exposed. Before every connect, the host is resolved and
every address it resolves to must be public, or listed in
``INVANA_EGRESS_ALLOW`` (comma-separated hosts or CIDRs; empty by default)::

    await check_egress("https://api.githubcopilot.com/mcp/")   # passes
    await check_egress("http://169.254.169.254/latest/")        # ValidationFailed
"""

import asyncio
import ipaddress
import os
import socket
from urllib.parse import urlsplit

from invana.backend.core.errors import ValidationFailed

ALLOW_VARIABLE = "INVANA_EGRESS_ALLOW"

type Address = ipaddress.IPv4Address | ipaddress.IPv6Address


def _allowed() -> tuple[set[str], list[ipaddress.IPv4Network | ipaddress.IPv6Network]]:
    hosts: set[str] = set()
    networks = []
    for entry in filter(None, (e.strip() for e in os.environ.get(ALLOW_VARIABLE, "").split(","))):
        try:
            networks.append(ipaddress.ip_network(entry, strict=False))
        except ValueError:
            hosts.add(entry.lower())
    return hosts, networks


def _internal(address: Address) -> bool:
    return not address.is_global or address.is_multicast


async def check_egress(url: str) -> None:
    """Refuse ``url`` when its host is internal and not allowed; ``ValidationFailed`` says why."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https", "smtp", "imap") or not parts.hostname:
        raise ValidationFailed(
            f"{url!r} is not a URL this connector can reach (http, https, smtp or imap, with a host)."
        )
    host = parts.hostname.lower()
    hosts, networks = _allowed()
    if host in hosts:
        return
    try:
        found = await asyncio.get_running_loop().getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except socket.gaierror:
        return  # an unknown name connects nowhere; the connect reports it
    for *_, sockaddr in found:
        address = ipaddress.ip_address(sockaddr[0])
        if _internal(address) and not any(address in network for network in networks):
            raise ValidationFailed(
                f"{host} resolves to {address}, inside this host's networks; add it to {ALLOW_VARIABLE} to allow it."
            )
