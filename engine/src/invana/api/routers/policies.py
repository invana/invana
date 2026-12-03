"""``/api/policies``: access policies, for the install's platform admin.

``check`` answers any signed-in person for their own agent and destination.

A policy says what an agent (its job) or an LLM provider or MCP server (its cap) may see, change and call. The
admin makes, changes, attaches, detaches and deletes them; showing more needs a fresh sign-in, and every change is
a ``policy_changed`` event. ``suggest`` drafts one from an agent's instructions and saves nothing.
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Query, status
from pydantic import BaseModel, ConfigDict

from invana.api.auth.deps import CurrentPrincipal, PlatformAdminPrincipal
from invana.api.deps import AccessContextDep, DatabaseDep
from invana.backend.graphs.graphs import get_graph
from invana.backend.policies.check import CheckOut, check_access
from invana.backend.policies.models import AttachedAs
from invana.backend.policies.store import (
    PolicyIn,
    PolicyOut,
    attach,
    delete_policy,
    detach,
    get_policy,
    list_policies,
    save_policy,
    suggest,
)

router = APIRouter(prefix="/api/policies", tags=["policies"])


class AttachIn(BaseModel):
    """What to attach to: one agent (as its job) or one connection (as its cap)."""

    model_config = ConfigDict(extra="forbid")

    agent_id: uuid.UUID | None = None
    connection_id: uuid.UUID | None = None


class SuggestIn(BaseModel):
    """The agent whose instructions the draft is made from."""

    agent_id: uuid.UUID


@router.get("")
async def policies(
    _: PlatformAdminPrincipal,
    database: DatabaseDep,
    graph: str | None = None,
    as_: Annotated[AttachedAs | None, Query(alias="as")] = None,
) -> list[PolicyOut]:
    """Every policy, the built-in first, filtered to those covering ``graph`` or attached ``as`` a job or a cap."""
    async with database.session() as session:
        return await list_policies(session, graph=graph, kind=as_)


@router.post("", status_code=status.HTTP_201_CREATED)
async def create(
    body: PolicyIn, principal: PlatformAdminPrincipal, database: DatabaseDep, context: AccessContextDep
) -> PolicyOut:
    """Make a policy; one that covers anything needs a fresh sign-in."""
    async with database.session() as session:
        return await save_policy(session, principal, context, body)


@router.post("/suggest")
async def suggested(body: SuggestIn, principal: PlatformAdminPrincipal, database: DatabaseDep) -> PolicyIn:
    """A draft from an agent's instructions: the models, fields and tools they name; nothing is saved."""
    async with database.session() as session:
        return await suggest(session, principal, agent_id=body.agent_id)


@router.get("/check")
async def check(
    agent: uuid.UUID,
    destination: uuid.UUID,
    principal: CurrentPrincipal,
    database: DatabaseDep,
    graph: str | None = None,
) -> CheckOut:
    """What the caller's agent gets at a destination: per field, path and tool, which side limited it."""
    async with database.session() as session:
        g = await get_graph(session, graph, principal.user_id) if graph else None
        return await check_access(session, principal, agent_id=agent, destination_id=destination, graph=g)


@router.get("/{policy_id}")
async def one(policy_id: uuid.UUID, _: PlatformAdminPrincipal, database: DatabaseDep) -> PolicyOut:
    """One policy with its four tabs and what it is attached to."""
    async with database.session() as session:
        return await get_policy(session, policy_id)


@router.put("/{policy_id}")
async def replace(
    policy_id: uuid.UUID,
    body: PolicyIn,
    principal: PlatformAdminPrincipal,
    database: DatabaseDep,
    context: AccessContextDep,
) -> PolicyOut:
    """Replace a policy's tabs; one that shows more needs a fresh sign-in."""
    async with database.session() as session:
        return await save_policy(session, principal, context, body, policy_id)


@router.delete("/{policy_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove(
    policy_id: uuid.UUID, principal: PlatformAdminPrincipal, database: DatabaseDep, context: AccessContextDep
) -> None:
    """Delete a policy that is neither built in nor attached."""
    async with database.session() as session:
        await delete_policy(session, principal, context, policy_id)


@router.post("/{policy_id}/attachments")
async def attached(
    policy_id: uuid.UUID,
    body: AttachIn,
    principal: PlatformAdminPrincipal,
    database: DatabaseDep,
    context: AccessContextDep,
) -> PolicyOut:
    """Attach as an agent's job or a connection's cap, replacing the one it had."""
    async with database.session() as session:
        return await attach(
            session, principal, context, policy_id, agent_id=body.agent_id, connection_id=body.connection_id
        )


@router.delete("/{policy_id}/attachments")
async def detached(
    policy_id: uuid.UUID,
    principal: PlatformAdminPrincipal,
    database: DatabaseDep,
    context: AccessContextDep,
    agent_id: uuid.UUID | None = None,
    connection_id: uuid.UUID | None = None,
) -> PolicyOut:
    """Detach from an agent or a connection; it sees nothing until another is attached."""
    async with database.session() as session:
        return await detach(session, principal, context, policy_id, agent_id=agent_id, connection_id=connection_id)
