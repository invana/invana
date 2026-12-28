"""``/api/policies``: access policies, each its person's.

A policy says what an agent (its job) or an LLM provider or MCP server (its cap) may see, change and call. A person
makes, changes, attaches, detaches and deletes their own, on their own agents and connections; another person's is
``not_found``, and the built-in **Metadata only** is read and attached by everyone, changed by no one. Showing more
needs a fresh sign-in, and every change is a ``policy_changed`` event. ``suggest`` drafts one from an agent's
instructions and saves nothing.
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Query, Request, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy.ext.asyncio import AsyncSession

from invana.api.auth.deps import CurrentPrincipal
from invana.api.deps import AccessContextDep, DatabaseDep, call_record
from invana.backend.access.identity.models import Principal
from invana.backend.core.db import Database
from invana.backend.graphdata.run import Acting
from invana.backend.graphs.graphs import get_graph
from invana.backend.policies.check import CheckOut, MoveOut, check_access, move
from invana.backend.policies.gains import Impact, impact
from invana.backend.policies.models import AttachedAs
from invana.backend.policies.overview import (
    Limit,
    Overview,
    SeesNothing,
    StoreView,
    limits,
    overview,
    sees_nothing,
    store_view,
)
from invana.backend.policies.records import CountIn, Matched, Preview, PreviewIn, count_matching, preview
from invana.backend.policies.store import (
    HistoryRow,
    ModeSet,
    PolicyIn,
    PolicyOut,
    SealedFilter,
    ToolMode,
    attach,
    delete_policy,
    detach,
    get_policy,
    list_policies,
    policy_history,
    save_policy,
    sealed_filters,
    set_tool_mode,
)
from invana.backend.policies.suggest import AgentFit, Drafting, Fit, Suggestion, fit, fits_of_policy, suggest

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
    principal: CurrentPrincipal,
    database: DatabaseDep,
    graph: str | None = None,
    as_: Annotated[AttachedAs | None, Query(alias="as")] = None,
) -> list[PolicyOut]:
    """The caller's policies, the built-in first, filtered to those covering ``graph`` or attached ``as`` a job or a
    cap."""
    async with database.session() as session:
        return await list_policies(session, principal, graph=graph, kind=as_)


@router.post("", status_code=status.HTTP_201_CREATED)
async def create(
    body: PolicyIn,
    principal: CurrentPrincipal,
    database: DatabaseDep,
    context: AccessContextDep,
    drafted_for: uuid.UUID | None = None,
    attach: bool = False,
) -> PolicyOut:
    """Make a policy; one that covers anything needs a fresh sign-in. ``drafted_for``: the caller's agent whose
    instructions it was made from; with ``attach``, it is also made that agent's job, in the same change."""
    async with database.session() as session:
        return await save_policy(session, principal, context, body, drafted_for=drafted_for, attach_it=attach)


def _drafting(request: Request, database: Database) -> Drafting:
    state = request.app.state
    return Drafting(database, state.connector_pool, state.secret_box, state.settings.encryption_key)


@router.post("/suggest")
async def suggested(
    body: SuggestIn, request: Request, principal: CurrentPrincipal, database: DatabaseDep
) -> Suggestion:
    """A draft from the caller's agent's instructions, each row with why; nothing is saved, no tool switched on."""
    async with database.session() as session:
        return await suggest(session, _drafting(request, database), principal, agent_id=body.agent_id)


@router.post("/fit")
async def fits(body: SuggestIn, request: Request, principal: CurrentPrincipal, database: DatabaseDep) -> list[Fit]:
    """The caller's policies against their agent's job: fits, short of it, or more than it needs, and why."""
    async with database.session() as session:
        return await fit(session, _drafting(request, database), principal, agent_id=body.agent_id)


@router.get("/overview")
async def the_map(principal: CurrentPrincipal, database: DatabaseDep, graph: str | None = None) -> Overview:
    """The map: the caller's agents and their jobs, their policies and what each reaches, the caps and destinations;
    with ``graph``, the policies with a model in that Graph and the agents they are the job of."""
    async with database.session() as session:
        g = await get_graph(session, graph, principal.user_id) if graph else None
        return await overview(session, principal, g)


@router.get("/sees-nothing")
async def blind(principal: CurrentPrincipal, database: DatabaseDep) -> list[SeesNothing]:
    """The caller's agents with no job, and their LLM providers and MCP servers with no cap."""
    async with database.session() as session:
        return await sees_nothing(session, principal)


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


def _acting(request: Request, session: AsyncSession, principal: Principal) -> Acting:
    state = request.app.state
    return Acting(session, state.connector_pool, principal, state.settings, call_record(request))


@router.post("/records/count")
async def records_count(body: CountIn, request: Request, principal: CurrentPrincipal, database: DatabaseDep) -> Matched:
    """How many of a type's records its Which records filters keep, of all it holds; nothing is saved."""
    async with database.session() as session:
        return await count_matching(_acting(request, session, principal), body)


@router.post("/sealed")
async def sealed(body: PolicyIn, principal: CurrentPrincipal, database: DatabaseDep) -> list[SealedFilter]:
    """Each Which records filter on a field the tabs seal, and the row that seals it: what Save would refuse as
    ``policy.invalid``; nothing is saved."""
    async with database.session() as session:
        return await sealed_filters(session, principal, body)


@router.post("/preview")
async def one_record(body: PreviewIn, request: Request, principal: CurrentPrincipal, database: DatabaseDep) -> Preview:
    """The first record inside the tabs' Which records, as a tool call would carry it under them; nothing is saved."""
    async with database.session() as session:
        return await preview(_acting(request, session, principal), body)


@router.get("/move")
async def move_agent(
    agent: uuid.UUID, to: uuid.UUID, principal: CurrentPrincipal, database: DatabaseDep, llm: str | None = None
) -> MoveOut:
    """What sending the caller's agent to the LLM ``llm`` of the provider ``to`` would change; nothing is saved."""
    async with database.session() as session:
        return await move(session, principal, agent_id=agent, to_id=to, llm=llm)


@router.get("/{policy_id}")
async def one(policy_id: uuid.UUID, principal: CurrentPrincipal, database: DatabaseDep) -> PolicyOut:
    """One of the caller's policies, or the built-in, with its four tabs and what it is attached to."""
    async with database.session() as session:
        return await get_policy(session, principal, policy_id)


@router.get("/{policy_id}/history")
async def history(policy_id: uuid.UUID, principal: CurrentPrincipal, database: DatabaseDep) -> list[HistoryRow]:
    """Every change of one of the caller's policies, newest first: who, when, what, and whether it showed more."""
    async with database.session() as session:
        return await policy_history(session, principal, policy_id)


@router.get("/{policy_id}/fits")
async def fits_by_agent(
    policy_id: uuid.UUID, request: Request, principal: CurrentPrincipal, database: DatabaseDep
) -> list[AgentFit]:
    """This policy against each of the caller's agents' jobs, drafted by names only, so no LLM is called."""
    async with database.session() as session:
        return await fits_of_policy(session, _drafting(request, database), principal, policy_id)


@router.get("/{policy_id}/limits")
async def what_limits_it(policy_id: uuid.UUID, principal: CurrentPrincipal, database: DatabaseDep) -> list[Limit]:
    """Per agent this policy is the job of, at each place it sends: the cap there and what it holds back."""
    async with database.session() as session:
        return await limits(session, principal, policy_id)


@router.post("/{policy_id}/impact")
async def who_gains(
    policy_id: uuid.UUID,
    body: PolicyIn,
    request: Request,
    principal: CurrentPrincipal,
    database: DatabaseDep,
    version: int | None = None,
) -> Impact:
    """Who would get more, and of what, were the policy's tabs these, and who gains nothing and why; nothing is
    saved. Its ``seen``, sent back on saving, refuses the save when that list no longer holds.
    ``version``: the version the tabs were made from; when the policy
    has moved on, 409 ``policy.gains_changed``."""
    async with database.session() as session:
        return await impact(session, request.app.state.connector_pool, principal, policy_id, body, version)


@router.get("/{policy_id}/stores/{connection_id}")
async def as_it_sees_it(
    policy_id: uuid.UUID, connection_id: uuid.UUID, request: Request, principal: CurrentPrincipal, database: DatabaseDep
) -> StoreView:
    """A file store's folders, from its first files, with what the policy gives the files in each."""
    async with database.session() as session:
        return await store_view(session, request.app.state.connector_pool, principal, policy_id, connection_id)


@router.post("/{policy_id}/tools")
async def tool_mode(
    policy_id: uuid.UUID,
    body: ToolMode,
    principal: CurrentPrincipal,
    database: DatabaseDep,
    context: AccessContextDep,
) -> ModeSet:
    """Set one tool's mode in a policy, a fresh sign-in when it shows more; and how many agents have it as their
    job."""
    async with database.session() as session:
        return await set_tool_mode(session, principal, context, policy_id, body)


@router.put("/{policy_id}")
async def replace(
    policy_id: uuid.UUID,
    body: PolicyIn,
    principal: CurrentPrincipal,
    database: DatabaseDep,
    context: AccessContextDep,
    seen: str | None = None,
) -> PolicyOut:
    """Replace a policy's tabs; one that shows more needs a fresh sign-in. ``seen``: the ``seen`` of the impact the
    person confirmed; when who gains what has changed since, 409 ``policy.gains_changed`` and nothing is saved."""
    async with database.session() as session:
        return await save_policy(session, principal, context, body, policy_id, seen=seen)


@router.delete("/{policy_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove(
    policy_id: uuid.UUID, principal: CurrentPrincipal, database: DatabaseDep, context: AccessContextDep
) -> None:
    """Delete a policy that is neither built in nor attached."""
    async with database.session() as session:
        await delete_policy(session, principal, context, policy_id)


@router.post("/{policy_id}/attachments")
async def attached(
    policy_id: uuid.UUID,
    body: AttachIn,
    principal: CurrentPrincipal,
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
    principal: CurrentPrincipal,
    database: DatabaseDep,
    context: AccessContextDep,
    agent_id: uuid.UUID | None = None,
    connection_id: uuid.UUID | None = None,
) -> PolicyOut:
    """Detach from an agent or a connection; it sees nothing until another is attached."""
    async with database.session() as session:
        return await detach(session, principal, context, policy_id, agent_id=agent_id, connection_id=connection_id)
