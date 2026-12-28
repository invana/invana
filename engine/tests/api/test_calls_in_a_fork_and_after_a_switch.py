"""What Events says of an MCP call made in a fork, whose value came from its parent's turns, and of an approved call
whose tool was switched off before it ran.

Runs against a real MCP server the test starts, the test Postgres and the test Neo4j's two airports.
"""

import json
import uuid

import pytest

from invana.backend.ai import mcp_tools
from invana.backend.ai.sessions import Session, Turn, TurnState
from invana.backend.ai.tools.registry import call
from invana.backend.policies.errors import ToolDenied
from invana.backend.policies.gateway import clear_texts
from invana.backend.policies.models import StepKind
from tests.api.test_assistant import airports  # noqa: F401 - the fixture
from tests.api.test_mcp_tool_calls import flights  # noqa: F401 - the fixture
from tests.api.test_values_the_llm_wrote import Booking, booking  # noqa: F401 - the fixture


async def _read(booking: Booking, turn: int, code: str) -> None:  # noqa: F811 - the fixture
    """The conversation's turn ``turn``, which reads the airport ``code``."""
    run, _ = await booking.run()
    async with run.database.session() as session:
        session.add(Turn(session_id=booking.session, n=turn, question=f"Where is {code}?", state=TurnState.ANSWERED))
    run.gate.turn_n = turn
    await call(run, "find_records", {"model": "Air", "type": "airport", "where": {"code": code}})


async def _fork(booking: Booking, parent: uuid.UUID, at: int) -> uuid.UUID:  # noqa: F811 - the fixture
    """A session that carries on from ``parent`` at its turn ``at``."""
    run, _ = await booking.run()
    async with run.database.session() as session:
        row = Session(user_id=run.principal.user_id, llm="stub", title="", forked_from=parent, forked_at_turn=at)
        session.add(row)
        await session.flush()
        return row.id


def test_a_call_in_a_fork_names_the_fields_of_the_parent_turns_it_reads_and_of_no_later_one(
    booking: Booking,  # noqa: F811 - the fixture
) -> None:
    async def turns() -> None:
        parent = booking.session
        await _read(booking, 1, "DUB")
        await _read(booking, 2, "SNN")
        fork = await _fork(booking, parent, 1)
        booking.session = await _fork(booking, fork, 1)  # a fork of the fork reads the same turn
        run, offer = await booking.run()
        await mcp_tools.call(run, offer, {"code": "to Dublin"})
        await mcp_tools.call(run, offer, {"code": "to Shannon"})  # read after the fork
        async with run.database.session() as session:
            await clear_texts(session, [parent])
        run, offer = await booking.run()
        assert run.gate.readable == {}  # the parent's text cleared, its values with it

    booking.client.portal.call(turns)
    inherited, later = booking.calls()

    assert [(f["target"], f["level"]) for f in inherited["fields"]] == [("Air.airport.name", "readable")]
    assert "to Dublin" in inherited["sent"]
    assert later["fields"] == []


@pytest.mark.parametrize("named", [True, False], ids=["with a real value", "with none"])
def test_an_approved_call_whose_tool_was_switched_off_is_refused_and_shows_nothing_as_sent(
    booking: Booking,  # noqa: F811 - the fixture
    named: bool,
) -> None:
    async def waits() -> tuple[uuid.UUID, dict[str, str]]:
        """The step of a call that waits, opened as a request opens it, and its arguments."""
        run, offer = await booking.run()
        await call(run, "find_records", {"model": "Air", "type": "airport"})
        arguments = {"code": "to Dublin" if named else "BA1"}
        sent = json.dumps(arguments)
        return await run.gate.open(StepKind.TOOL, offer.connection, offer.tool, sent=sent), arguments

    async def approved(step: uuid.UUID, arguments: dict[str, str]) -> None:
        run, offer = await booking.run()
        with pytest.raises(ToolDenied):
            await mcp_tools.call(run, offer, arguments, step=step)

    step, arguments = booking.client.portal.call(waits)
    off = {"access": {"find_flight": False}}
    booking.client.patch(f"/api/connections/{booking.server}/tools", json=off, headers=booking.owner)
    booking.client.portal.call(approved, step, arguments)
    [detail] = booking.calls()

    assert (detail["state"], detail["refusal"]) == ("refused", "access.tool_denied")
    assert (detail["refusal_detail"]["side"], detail["refusal_detail"]["target"]) == ("settings", "flights.find_flight")
    assert detail["sent"] is None
    assert detail["fields"] == detail["carried"] == []
