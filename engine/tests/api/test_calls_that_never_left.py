"""What Events says of an approved call that never left, and of one that timed out after it was let through.

Runs against a real MCP server the test starts, the test Postgres and the test Neo4j's two airports.
"""

import json
import uuid
from collections.abc import Callable, Iterator

import pytest
from fastapi.testclient import TestClient

from invana.backend.ai import mcp_tools
from invana.backend.ai.tools.registry import call
from invana.backend.core.errors import SourceUnavailable
from invana.backend.policies.errors import ToolDenied
from invana.backend.policies.models import StepKind
from tests.api.test_assistant import airports  # noqa: F401 - the fixture
from tests.api.test_connections import _bearer
from tests.api.test_values_the_llm_wrote import Booking
from tests.conftest import Account
from tests.mcp_server import McpTestServer, start_mcp_server


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch) -> Iterator[McpTestServer]:
    monkeypatch.setenv("INVANA_EGRESS_ALLOW", "127.0.0.1")
    running = start_mcp_server()
    yield running
    running.stop()


@pytest.fixture
def booking(
    airports: None,  # noqa: F811 - the fixture
    server: McpTestServer,
    client: TestClient,
    add_user: Callable[..., Account],
) -> Booking:
    return Booking(client, _bearer(client, add_user("grace")), server.url)


async def _waiting(booking: Booking, code: str) -> uuid.UUID:
    """The step of a call that waits, opened as a request opens it."""
    run, offer = await booking.run()
    return await run.gate.open(StepKind.TOOL, offer.connection, offer.tool, sent=json.dumps({"code": code}))


def test_an_approved_call_whose_tool_is_no_longer_offered_is_refused_and_shows_nothing_as_sent(
    booking: Booking,
) -> None:
    async def turns() -> None:
        step = await _waiting(booking, "BA1")
        run, offer = await booking.run()
        with pytest.raises(ToolDenied):
            await call(run, offer.spec.name, {"code": "BA1"}, approved=step)

    booking.client.portal.call(turns)
    [detail] = booking.calls()

    assert (detail["state"], detail["refusal"]) == ("refused", "access.tool_denied")
    assert detail["sent"] is None
    assert detail["fields"] == []


def test_a_call_whose_server_is_gone_before_it_is_let_through_keeps_nothing_as_sent(
    booking: Booking, server: McpTestServer
) -> None:
    async def turns() -> None:
        step = await _waiting(booking, "BA1")
        run, offer = await booking.run()
        server.stop()
        with pytest.raises(SourceUnavailable):
            await mcp_tools.call(run, offer, {"code": "BA1"}, step=step)

    booking.client.portal.call(turns)
    [detail] = booking.calls()

    assert (detail["state"], detail["sent"]) == ("failed", "")


def test_a_call_that_times_out_after_it_was_let_through_keeps_what_it_sent(
    booking: Booking, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(mcp_tools, "CALL_SECONDS", 1.5)

    async def turn() -> None:
        run, offer = await booking.run()
        with pytest.raises(SourceUnavailable):
            await mcp_tools.call(run, offer, {"code": "SLOW"})

    booking.client.portal.call(turn)
    [detail] = booking.calls()

    assert detail["state"] == "failed"
    assert "SLOW" in detail["sent"]
