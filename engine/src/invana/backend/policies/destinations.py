"""Private or Cloud: where an LLM provider or MCP server sends what it is given.

A destination is **Private** when every address its host resolves to is loopback, in a private range, or in a
network the install lists (``private_networks``); else it is **Cloud**. A connection with no host in its settings
(a vendor's SDK that picks its own) is Cloud. The label changes nothing on its own; attaching a cap that sends
values to a Cloud destination needs a fresh sign-in::

    networks = await private_networks(session)
    await is_private(connection, networks)   # True for http://localhost:11434
"""

import asyncio
import ipaddress
import socket
from typing import Literal
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.connectors.connections import Connection, connector_kind
from invana.backend.connectors.sources.llm.base import LlmProvider
from invana.backend.connectors.sources.tools.base import ToolConnector
from invana.backend.policies.models import PrivateNetwork

type Network = ipaddress.IPv4Network | ipaddress.IPv6Network

HOST_KEYS = ("url", "endpoint_url", "host", "smtp_host")  # where a connection's settings name its host


type DestinationKind = Literal["llm", "mcp"]


def destination_kind(connection: Connection) -> DestinationKind | None:
    """``llm`` for an LLM provider, ``mcp`` for an MCP or tool server; null for anything else (a store, a Graph)."""
    cls = connector_kind(connection.kind)
    if issubclass(cls, LlmProvider):
        return "llm"
    if issubclass(cls, ToolConnector):
        return "mcp"
    return None


def host_of(connection: Connection) -> str | None:
    """The host ``connection`` sends to, from its settings; None when it names none."""
    for key in HOST_KEYS:
        value = (connection.config or {}).get(key)
        if not value:
            continue
        value = str(value)
        host = urlsplit(value).hostname if "://" in value else value.split(":")[0]
        if host:
            return host.lower()
    return None


async def private_networks(session: AsyncSession) -> list[Network]:
    """The networks the install counts as Private, beside loopback and the private ranges."""
    return [ipaddress.ip_network(str(c), strict=False) for c in await session.scalars(select(PrivateNetwork.cidr))]


async def is_private(connection: Connection, networks: list[Network]) -> bool:
    """Whether every address ``connection``'s host resolves to is loopback, private or listed."""
    host = host_of(connection)
    if host is None:
        return False
    try:
        found = await asyncio.get_running_loop().getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except socket.gaierror:
        return False
    addresses = {ipaddress.ip_address(sockaddr[0]) for *_, sockaddr in found}
    return bool(addresses) and all(a.is_loopback or a.is_private or any(a in n for n in networks) for a in addresses)
