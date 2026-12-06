"""Tool requests: a call the job's mode is ``ask`` for, waiting for its person.

``call()`` saves a request when an assistant's tool call is ``ask`` and raises ``Waits``; the runtime keeps the turn
``waiting`` and its stream ends. The person approves or denies it, and the turn carries on from where it waited::

    event = await save(run, "find_flight", server, {"code": "BA1"}, step, verb="read", destructive=False, policy="Ops")
    raise Waits(event)                                     # pending, expires in the ask hours; policy: the job's name

    decided = await decide(session, RunsPerson(), principal, key, request_id, scope=Scope.SESSION)  # None denies
    await approved_in_session(session, session_id, "find_flight", server.id)  # True: the next call runs unasked

Approving runs the arguments saved with the request, never asked of the LLM again. **Approve once** is this call;
**Approve for this conversation** lets the tool run, with any arguments, for the rest of the session. A request not
decided by ``expires_at`` is expired by the daily sweep (``expire``): its step is refused and its turn stopped.
Stopping a run that waits (``stop_waiting``) denies its pending request the same way, as its person's decision.

Who may decide a request is the ``Approver`` seam's to say: Invana's, ``RunsPerson``, lets only the run's person; an
extension replaces it in ``services``.
"""

import json
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import TYPE_CHECKING, Any, Protocol

from pydantic import BaseModel
from sqlalchemy import Enum, ForeignKey, LargeBinary, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from invana.backend.access.identity.models import Principal
from invana.backend.ai.errors import RequestDecided
from invana.backend.ai.sessions import Turn, TurnState
from invana.backend.connectors.connections import Connection
from invana.backend.core.db import Base, HasCreatedAt, HasId, utcnow
from invana.backend.core.errors import NotFound
from invana.backend.core.secrets import SecretBox
from invana.backend.policies.errors import RequestDenied, RequestExpired
from invana.backend.policies.gateway import StandIns
from invana.backend.policies.models import RunStep, StepState

if TYPE_CHECKING:
    from invana.backend.ai.tools.registry import ToolRun


def _enum(kind: type[StrEnum], name: str) -> Enum:
    return Enum(kind, name=name, values_callable=lambda e: [m.value for m in e])


class State(StrEnum):
    """Where a request is."""

    PENDING = "pending"
    APPROVED = "approved"
    DENIED = "denied"
    EXPIRED = "expired"


class Scope(StrEnum):
    """What an approval covers."""

    ONCE = "once"  # this call
    SESSION = "session"  # this tool in this session, any arguments


class ToolRequest(HasId, HasCreatedAt, Base):
    """A tool call waiting for its person under ``ask``."""

    __tablename__ = "tool_requests"

    session_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("assistant_sessions.id", ondelete="CASCADE"), index=True)
    turn_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("assistant_turns.id", ondelete="CASCADE"))
    step_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("run_steps.id", ondelete="CASCADE")
    )  # the call's step, open while it waits
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    agent_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("agents.id", ondelete="SET NULL"))
    tool: Mapped[str]  # the tool's own name: Invana's, or the MCP server's
    connection_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("connections.id", ondelete="SET NULL")
    )  # the MCP server; null for one of Invana's own tools
    arguments: Mapped[bytes] = mapped_column(LargeBinary)  # encrypted: as the LLM wrote them, stand-ins in place
    verb: Mapped[str]  # read or write for Invana's own tools; read, create, update or delete for an MCP server's
    destructive: Mapped[bool]  # the tool warns it destroys what it touches
    state: Mapped[State] = mapped_column(_enum(State, "tool_request_state"), default=State.PENDING)
    scope: Mapped[Scope | None] = mapped_column(_enum(Scope, "tool_request_scope"))  # set on approve
    decided_at: Mapped[datetime | None]
    expires_at: Mapped[datetime]


class RequestOut(BaseModel):
    """A request as its person reads it: the arguments with each stand-in swapped back, and where it stands in its
    run."""

    id: uuid.UUID
    session_id: uuid.UUID
    turn_n: int  # the turn of the run that waits on it
    step_id: uuid.UUID  # the call's step in the run, open while it waits
    tool: str
    connection_id: uuid.UUID | None
    connection: str | None  # the MCP server's name; null for one of Invana's own tools
    verb: str  # read or write for Invana's own tools; read, create, update or delete for an MCP server's
    destructive: bool
    arguments: dict[str, Any]
    state: State
    scope: Scope | None
    decided_at: datetime | None
    expires_at: datetime
    created_at: datetime


class Approver(Protocol):
    """Who may decide a tool request."""

    async def can_decide(self, principal: Principal, request: ToolRequest) -> bool:
        """Whether ``principal`` may approve or deny ``request``."""
        ...


class RunsPerson:
    """Invana's ``Approver``: the run's person decides their own requests, and no one else."""

    async def can_decide(self, principal: Principal, request: ToolRequest) -> bool:
        """Whether ``principal`` is the person the request's run is for."""
        return request.user_id == principal.user_id


class Waits(Exception):
    """A tool call saved as a request: the turn waits. ``event`` is the ``request`` event's data."""

    def __init__(self, event: dict[str, Any]) -> None:
        super().__init__(event["id"])
        self.event = event


@dataclass(frozen=True)
class Decided:
    """A decided request, as the turn it waited in carries on: its step, and the arguments as saved."""

    id: uuid.UUID
    turn_id: uuid.UUID
    step_id: uuid.UUID
    tool: str
    arguments: dict[str, Any]
    approved: bool


async def save(
    run: ToolRun,
    tool: str,
    server: Connection | None,
    arguments: dict[str, Any],
    step_id: uuid.UUID,
    *,
    verb: str,
    destructive: bool,
    policy: str | None,
) -> dict[str, Any]:
    """Save the call as a pending request on ``step_id``; the ``request`` event's data. ``policy``: the name of the job
    whose mode for the tool is ``ask``."""
    assert run.gate is not None and run.session_id is not None and run.turn_id is not None
    expires = utcnow() + timedelta(hours=run.settings.assistant_ask_hours)
    async with run.database.session() as session:
        row = ToolRequest(
            session_id=run.session_id,
            turn_id=run.turn_id,
            step_id=step_id,
            user_id=run.principal.user_id,
            agent_id=run.agent_id,
            tool=tool,
            connection_id=server.id if server else None,
            arguments=SecretBox(run.settings.encryption_key).encrypt({"arguments": json.dumps(arguments)}),
            verb=verb,
            destructive=destructive,
            expires_at=expires,
        )
        session.add(row)
        await session.flush()
        request_id = row.id
    shown, _ = run.gate.stand_ins.swap_back(json.dumps(arguments, ensure_ascii=False))
    return {
        "id": str(request_id),
        "tool": tool,
        "connection": server.name if server else None,
        "verb": verb,
        "destructive": destructive,
        "policy": policy,
        "arguments": json.loads(shown),
        "expires_at": expires.isoformat(),
    }


async def approved_in_session(
    session: AsyncSession, session_id: uuid.UUID, tool: str, connection_id: uuid.UUID | None
) -> bool:
    """Whether the person approved ``tool`` for the rest of the session ``session_id``."""
    found = await session.scalar(
        select(ToolRequest.id)
        .where(
            ToolRequest.session_id == session_id,
            ToolRequest.tool == tool,
            ToolRequest.connection_id.is_not_distinct_from(connection_id),
            ToolRequest.state == State.APPROVED,
            ToolRequest.scope == Scope.SESSION,
        )
        .limit(1)
    )
    return found is not None


async def decidable(
    session: AsyncSession, approver: Approver, principal: Principal, request_id: uuid.UUID
) -> ToolRequest:
    """The request ``request_id`` when ``approver`` lets ``principal`` decide it; else it is not found."""
    row = await session.get(ToolRequest, request_id)
    if row is None or not await approver.can_decide(principal, row):
        raise NotFound(f"No request {request_id}.")
    return row


async def _refuse_step(session: AsyncSession, step_id: uuid.UUID, error: RequestDenied | RequestExpired) -> None:
    await session.execute(
        update(RunStep)
        .where(RunStep.id == step_id)
        .values(state=StepState.REFUSED, refusal=error.code, refusal_detail={"detail": error.detail, **error.extra})
    )


async def decide(
    session: AsyncSession,
    approver: Approver,
    principal: Principal,
    key: str,
    request_id: uuid.UUID,
    *,
    scope: Scope | None,
) -> Decided:
    """Approve a pending request ``approver`` lets ``principal`` decide, for ``scope``, or deny it when ``scope`` is
    None; its turn runs again.

    A denied request's step is refused ``access.request_denied``. One already decided or past its hours is
    ``request.decided``.
    """
    row = await decidable(session, approver, principal, request_id)
    state = State.APPROVED if scope is not None else State.DENIED
    decided = await session.scalar(
        update(ToolRequest)
        .where(ToolRequest.id == row.id, ToolRequest.state == State.PENDING, ToolRequest.expires_at > utcnow())
        .values(state=state, scope=scope, decided_at=utcnow())
        .returning(ToolRequest.id)
    )
    running = await session.scalar(
        update(Turn)
        .where(Turn.id == row.turn_id, Turn.state == TurnState.WAITING)
        .values(state=TurnState.RUNNING)
        .returning(Turn.id)
    )
    if decided is None or running is None:
        raise RequestDecided("This request is already decided, or it expired.")
    if scope is None:
        await _refuse_step(session, row.step_id, RequestDenied(f"The person denied {row.tool}.", target=row.tool))
    arguments = json.loads(SecretBox(key).decrypt(row.arguments)["arguments"])
    return Decided(row.id, row.turn_id, row.step_id, row.tool, arguments, approved=scope is not None)


async def list_requests(
    session: AsyncSession, principal: Principal, key: str, state: State | None = None
) -> list[RequestOut]:
    """The person's requests, newest first, with ``state`` only when given; the arguments as the person reads them."""
    query = (
        select(ToolRequest, Turn.n)
        .join(Turn, Turn.id == ToolRequest.turn_id)
        .where(ToolRequest.user_id == principal.user_id)
        .order_by(ToolRequest.created_at.desc())
    )
    if state is not None:
        query = query.where(ToolRequest.state == state)
    box = SecretBox(key)
    stand_ins: dict[uuid.UUID, StandIns] = {}
    out = []
    for row, turn_n in (await session.execute(query)).all():
        if row.session_id not in stand_ins:
            stand_ins[row.session_id] = StandIns(box, key.encode(), row.session_id)
            await stand_ins[row.session_id].load(session)
        shown, _ = stand_ins[row.session_id].swap_back(box.decrypt(row.arguments)["arguments"])
        server = await session.get(Connection, row.connection_id) if row.connection_id else None
        out.append(
            RequestOut(
                id=row.id,
                session_id=row.session_id,
                turn_n=turn_n,
                step_id=row.step_id,
                tool=row.tool,
                connection_id=row.connection_id,
                connection=server.name if server else None,
                verb=row.verb,
                destructive=row.destructive,
                arguments=json.loads(shown),
                state=row.state,
                scope=row.scope,
                decided_at=row.decided_at,
                expires_at=row.expires_at,
                created_at=row.created_at,
            )
        )
    return out


async def expire(session: AsyncSession) -> int:
    """Expire every pending request past its hours: its step refused ``access.request_expired``, its turn stopped
    with what it read kept; the number expired."""
    expired = (
        await session.execute(
            update(ToolRequest)
            .where(ToolRequest.state == State.PENDING, ToolRequest.expires_at <= utcnow())
            .values(state=State.EXPIRED, decided_at=utcnow())
            .returning(ToolRequest.step_id, ToolRequest.turn_id, ToolRequest.tool)
        )
    ).all()
    for step_id, turn_id, tool in expired:
        await _refuse_step(session, step_id, RequestExpired(f"No one decided {tool} in time.", target=tool))
        await session.execute(
            update(Turn)
            .where(Turn.id == turn_id, Turn.state == TurnState.WAITING)
            .values(state=TurnState.STOPPED, resume=None)
        )
    return len(expired)


async def stop_waiting(session: AsyncSession, session_id: uuid.UUID) -> bool:
    """Stop the session's waiting turn, its pending request denied as its person's decision: its step refused
    ``access.request_denied``, what the turn read kept. Whether a turn was waiting."""
    turns = (
        await session.scalars(
            update(Turn)
            .where(Turn.session_id == session_id, Turn.state == TurnState.WAITING)
            .values(state=TurnState.STOPPED, resume=None)
            .returning(Turn.id)
        )
    ).all()
    if not turns:
        return False
    denied = (
        await session.execute(
            update(ToolRequest)
            .where(ToolRequest.turn_id.in_(turns), ToolRequest.state == State.PENDING)
            .values(state=State.DENIED, decided_at=utcnow())
            .returning(ToolRequest.step_id, ToolRequest.tool)
        )
    ).all()
    for step_id, tool in denied:
        await _refuse_step(
            session, step_id, RequestDenied(f"The person stopped the run before deciding {tool}.", target=tool)
        )
    return True
