"""The webhook connector: one tool, ``send``, that posts an event to one URL.

The body is ``{"event", "payload", "sent_at"}`` as JSON. With a secret, each
request carries ``X-Invana-Timestamp`` and ``X-Invana-Signature: sha256=<hex>``,
the HMAC-SHA256 of ``"<timestamp>.<body>"``, so a receiver can check the sender
and refuse a replay::

    expected = hmac.new(secret, f"{timestamp}.".encode() + body, hashlib.sha256).hexdigest()

A 2xx answer returns its status; any other is ``SourceRefused``. Redirects are
not followed. It only sends; receiving events is a trigger, not a connector.
"""

import hashlib
import hmac
import json
import time
from datetime import UTC, datetime
from typing import Any

import httpx2
from pydantic import BaseModel, Field, SecretStr, ValidationError, field_validator

from invana.backend.connectors.sources.tools.base import ToolConnector, ToolContent, ToolResult, extra_headers
from invana.backend.connectors.sources.tools.egress import check_egress, guarded
from invana.backend.connectors.tools import Kind, Tool
from invana.backend.core.errors import SourceRefused, SourceUnavailable

TIMEOUT = 10.0  # seconds
SHOWN_BODY = 500  # characters of a refusing answer kept in the error

SEND = Tool(
    name="send",
    title="Send an event",
    description="Post an event and its payload to the webhook's URL.",
    input_schema={
        "type": "object",
        "properties": {
            "event": {"type": "string", "minLength": 1, "description": "What happened, e.g. decision.approved"},
            "payload": {"type": "object", "description": "The event's data."},
        },
        "required": ["event", "payload"],
        "additionalProperties": False,
    },
    kind=Kind.CREATE,
)


class WebhookSettings(BaseModel):
    """Where events go, and how they are signed."""

    url: str = Field(title="URL", description="Where each event is posted.")
    secret: SecretStr | None = Field(default=None, title="Signing secret", description="Signs every body; optional.")
    headers: SecretStr | None = Field(
        default=None, title="Extra headers", description='A JSON object, e.g. {"Authorization": "Bearer …"}'
    )

    @field_validator("headers")
    @classmethod
    def _json_object(cls, value: SecretStr | None) -> SecretStr | None:
        extra_headers(value)
        return value


class SendArguments(BaseModel):
    """What ``send`` takes."""

    event: str = Field(min_length=1)
    payload: dict[str, Any]


def signature(secret: str, timestamp: str, body: bytes) -> str:
    """The ``X-Invana-Signature`` value for ``body`` sent at ``timestamp``."""
    digest = hmac.new(secret.encode(), timestamp.encode() + b"." + body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


class WebhookConnector(ToolConnector):
    """Events to one URL, signed."""

    config: WebhookSettings

    async def open(self) -> None:
        """Nothing to start: each send opens its own request."""

    async def close(self) -> None:
        """Nothing held between sends."""

    async def version(self) -> str | None:
        """Check the URL may be reached; nothing is sent."""
        await check_egress(self.config.url)
        return None

    async def tools(self) -> list[Tool]:
        return [SEND]

    async def call(self, name: str, arguments: dict[str, Any]) -> ToolResult:
        if name != SEND.name:
            return ToolResult(content=[ToolContent(type="text", text=f"Unknown tool: {name}")], is_error=True)
        try:
            send = SendArguments.model_validate(arguments)
        except ValidationError as error:
            return ToolResult(content=[ToolContent(type="text", text=str(error))], is_error=True)
        await check_egress(self.config.url)
        body = json.dumps(
            {"event": send.event, "payload": send.payload, "sent_at": datetime.now(UTC).isoformat()},
            separators=(",", ":"),
        ).encode()
        headers = {**extra_headers(self.config.headers), "Content-Type": "application/json"}
        if self.config.secret is not None:
            timestamp = str(int(time.time()))
            headers["X-Invana-Timestamp"] = timestamp
            headers["X-Invana-Signature"] = signature(self.config.secret.get_secret_value(), timestamp, body)
        title = self.manifest.title
        try:
            async with guarded(httpx2.AsyncClient(timeout=TIMEOUT, follow_redirects=False)) as client:
                response = await client.post(self.config.url, content=body, headers=headers)
        except httpx2.TransportError as error:
            raise SourceUnavailable(f"{title} did not answer: {error or type(error).__name__}") from error
        if not response.is_success:
            raise SourceRefused(f"{title} answered {response.status_code}: {response.text[:SHOWN_BODY]}")
        return ToolResult(content=[ToolContent(type="json", data={"status": response.status_code})])
