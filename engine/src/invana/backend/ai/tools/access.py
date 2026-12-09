"""``access.read``: the person's access policies, what an agent gets where, and the steps their runs took; and
``access.propose``: the proposal kinds that make, change, attach and detach a policy.

Each tool calls the function its route in ``/api/policies`` or ``/api/activity`` calls, as the person, so a policy,
agent or step is only ever their own (and the built-in **Metadata only**). What a tool answers names policies, agents,
destinations, fields and levels; never a record's value, so a Which records filter is answered without its value::

    result = await call(run, "check_access", {"agent": "Explore", "field": "Air.passenger.name"})
    result.text     # {"agent": "Explore", "destination": "anthropic", "job": "Metadata only", "fields": [...]}

A policy step names its policy and agent by name and keeps the policy's ``version`` and the agent's ``updated_at``:
either moved by accept, the step is stale. Accepting calls ``save_policy``, ``attach`` or ``detach`` as the person,
with a fresh sign-in where the route needs one. A step on the proposing agent, or on its job, is refused
``access.self``::

    {"kind": "policy.attach", "policy": "Readers", "agent": "Records finder"}

``opening`` is the person's policies as the Access assistant's prompt starts with them.
"""

import uuid
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.ai.agents import Agent
from invana.backend.ai.proposals import Planned, ProposalStep, Proposing, Stale, Written, step_refused
from invana.backend.ai.tools.registry import Text, ToolResult, ToolRun, as_json, kind, skill, tool
from invana.backend.connectors.connections import Connection, list_connections
from invana.backend.core.errors import NotFound, ValidationFailed
from invana.backend.graphs.graphs import get_graph
from invana.backend.policies import activity, check, overview, store
from invana.backend.policies.compiled import attached
from invana.backend.policies.errors import PolicyInvalid, SelfTarget
from invana.backend.policies.models import AccessPolicy, AttachedAs, PolicyAttachment, StepKind, StepState

if TYPE_CHECKING:
    from invana.backend.ai.runtime import Context

ACCESS_READ = skill("access.read", "Read access")
ACCESS_PROPOSE = skill("access.propose", "Propose access changes")

FIELDS_SHOWN = 60  # fields check_access answers; the rest are counted
EVENTS = 20  # steps read_activity answers by default


def _attached(p: store.PolicyOut) -> list[str]:
    """What a policy is attached to, in words: ``job of Explore``, ``cap on anthropic``."""
    return [f"{'job of' if a.kind.value == 'job' else 'cap on'} {a.name}" for a in p.attached]


async def _policy_id(session: AsyncSession, run: ToolRun, name: str) -> uuid.UUID:
    """The id of the policy ``name`` the person may read: their own, or the built-in."""
    found = await session.scalar(select(AccessPolicy.id).where(AccessPolicy.name == name, store.visible(run.principal)))
    if found is None:
        raise NotFound(f"You have no policy named {name!r}; list_policies names them.")
    return found


async def _connection_names(session: AsyncSession, run: ToolRun) -> dict[uuid.UUID, str]:
    return {c.id: c.name for c in await list_connections(session, run.principal.user_id)}


class NoArguments(BaseModel):  # a tool that takes none
    pass


@tool("list_policies", ACCESS_READ, "The person's policies by name, each with what it is attached to and its Graphs.")
async def list_policies(run: ToolRun, _: NoArguments) -> ToolResult:
    """Every policy the person may read, the built-in first: its name, what it is attached to and its Graphs."""
    async with run.database.session() as session:
        policies = await store.list_policies(session, run.principal)
    found = [
        {"name": p.name, "attached": _attached(p), "graphs": p.graphs} | ({"built_in": True} if p.builtin else {})
        for p in policies
    ]
    return ToolResult(as_json({"policies": found}), result=f"{len(found)} policies")


class PolicyName(BaseModel):
    policy: Text


@tool(
    "read_policy",
    ACCESS_READ,
    "One policy's four tabs: the models and fields it gives at each level, which records, the file paths and tools; "
    "what it is attached to, and the fields a Graph's people rules hold lower.",
)
async def read_policy(run: ToolRun, args: PolicyName) -> ToolResult:
    """One policy as Access shows it; a Which records filter names its property and operator, never its value."""
    async with run.database.session() as session:
        p = await store.get_policy(session, run.principal, await _policy_id(session, run, args.policy))
        names = await _connection_names(session, run)
    answer = {
        "name": p.name,
        "note": p.note,
        "built_in": p.builtin,
        "attached": _attached(p),
        "models": [m.model_dump(mode="json") for m in p.models],
        "fields": [f.model_dump(mode="json") for f in p.fields],
        "records": [
            {"graph": r.graph, "type": r.type, "where": [f"{f.property} {f.op.value} …" for f in r.where]}
            for r in p.records
        ],
        "paths": [{"store": names.get(x.connection_id), "path": x.path, "access": x.access.value} for x in p.paths],
        "tools": [{"server": names.get(t.connection_id), "tool": t.tool, "mode": t.mode.value} for t in p.tools],
    }
    return ToolResult(as_json(answer))


class CheckAccess(BaseModel):
    agent: Text
    destination: Text | None = Field(
        default=None, description="An LLM provider or MCP server; the agent's LLM if left out."
    )
    graph: Text | None = Field(default=None, description="One Graph; every Graph its job reaches if left out.")
    field: Text | None = Field(default=None, description="Model.Type.field, or the start of one, to check only those.")


@tool(
    "check_access",
    ACCESS_READ,
    "What one of the person's agents gets at a destination: per field the job's level, the cap's, what it gets and "
    "the side that limits it (job, cap or people); its paths and tools; whether it can run.",
)
async def check_access(run: ToolRun, args: CheckAccess) -> ToolResult:
    """The Check page's answer for an agent at a destination, its fields narrowed to ``field`` when named."""
    async with run.database.session() as session:
        agent = await session.scalar(
            select(Agent).where(Agent.user_id == run.principal.user_id, Agent.name == args.agent)
        )
        if agent is None:
            raise NotFound(f"You have no agent named {args.agent!r}.")
        if args.destination:
            names = {v: k for k, v in (await _connection_names(session, run)).items()}
            destination = names.get(args.destination)
        else:
            sends = await overview.llms_of(session, agent)
            destination = sends[0] if sends else None
        if destination is None:
            raise NotFound(f"Name the destination: {args.agent} has no LLM of its own and you have no default.")
        graph = await get_graph(session, args.graph, run.principal.user_id) if args.graph else None
        out = await check.check_access(
            session, run.principal, agent_id=agent.id, destination_id=destination, graph=graph
        )
        names = await _connection_names(session, run)
    fields = [f for f in out.fields if not args.field or f.target.startswith(args.field)]
    answer: dict[str, Any] = {
        "agent": out.agent,
        "destination": out.destination,
        "private": out.private,
        "job": out.job,
        "cap": out.cap,
        "can_run": out.can_run,
        "fields": [f.model_dump(mode="json", exclude={"used"}) for f in fields[:FIELDS_SHOWN]],
        "paths": [
            p.model_dump(mode="json", exclude={"connection_id"}) | {"store": names.get(p.connection_id)}
            for p in out.paths
        ],
        "tools": [
            t.model_dump(mode="json", exclude={"connection_id"}) | {"server": names.get(t.connection_id)}
            for t in out.tools
        ],
    }
    if len(fields) > FIELDS_SHOWN:
        answer["more_fields"] = len(fields) - FIELDS_SHOWN
    if out.last_refusal is not None:
        answer["last_refusal"] = out.last_refusal.model_dump(mode="json")
    return ToolResult(as_json(answer), result=f"{len(fields):,} fields")


class PolicyChange(BaseModel):
    policy: Text
    models: list[store.ModelLevel] | None = Field(default=None, description="The models tab as it would be.")
    fields: list[store.FieldLevel] | None = Field(default=None, description="The fields tab as it would be.")


@tool(
    "policy_impact",
    ACCESS_READ,
    "Who would get more, and of what, were a policy's models or fields tabs as given (a tab left out stays): every "
    "agent it is the job of and every agent sending where it is the cap. Nothing is saved.",
)
async def policy_impact(run: ToolRun, args: PolicyChange) -> ToolResult:
    """The impact of a change to a policy's models or fields, as Access shows it before a save."""
    async with run.database.session() as session:
        policy_id = await _policy_id(session, run, args.policy)
        now = await store.get_policy(session, run.principal, policy_id)
        tabs = store.PolicyIn.model_validate(now.model_dump()).model_copy(
            update={k: v for k, v in (("models", args.models), ("fields", args.fields)) if v is not None}
        )
        gains = await overview.impact(session, run.pool, run.principal, policy_id, tabs)
    answer = [
        g.model_dump(mode="json", include={"agent", "destination", "kind", "private", "fields", "more_fields", "tools"})
        | {"paths": [p.path for p in g.paths]}
        | ({"gains_nothing": "its job gives none of it"} if g.nothing else {})
        for g in gains
    ]
    return ToolResult(as_json({"gains": answer}), result=f"{len(answer)} agents")


class ReadActivity(BaseModel):
    agent: Text | None = None
    kind: StepKind | None = None
    state: StepState | None = Field(default=None, description="refused: the steps a policy refused.")
    field: Text | None = Field(default=None, description="Model.Type.field: the steps that carried it.")
    limit: int = Field(default=EVENTS, ge=1, le=50)


@tool(
    "read_activity",
    ACCESS_READ,
    "The steps the person's runs took, newest first: kind, where they went, refused or sent, the job and cap, and the "
    "fields they carried.",
)
async def read_activity(run: ToolRun, args: ReadActivity) -> ToolResult:
    """The person's steps as Access's Activity lists them; never what a step sent."""
    async with run.database.session() as session:
        agent_id = None
        if args.agent:
            agent_id = await session.scalar(
                select(Agent.id).where(Agent.user_id == run.principal.user_id, Agent.name == args.agent)
            )
            if agent_id is None:
                raise NotFound(f"You have no agent named {args.agent!r}.")
        f = activity.EventFilter(agent_id=agent_id, kind=args.kind, state=args.state, field=args.field)
        page = await activity.events(session, run.principal, f, limit=args.limit)
    keep = {"created_at", "run_id", "agent", "kind", "name", "destination", "state", "refusal", "rows", "job", "cap"}
    found = [e.model_dump(mode="json", include=keep) | {"carried": e.carried} for e in page.events]
    return ToolResult(as_json({"steps": found, "total": page.total, "runs": page.runs}), result=f"{page.total:,} steps")


async def opening(run: ToolRun) -> str:
    """The person's policies as the Access assistant's prompt starts with them: each by name, with what it is
    attached to."""
    async with run.database.session() as session:
        policies = await store.list_policies(session, run.principal)
    lines = ["Your policies:"]
    lines += [
        f"- {p.name}{' (built in)' if p.builtin else ''}: {', '.join(_attached(p)) or 'attached to nothing'}"
        for p in policies
    ]
    return "\n".join(lines)


async def _job_of(session: AsyncSession, agent_id: uuid.UUID | None) -> uuid.UUID | None:
    """The policy attached to the agent ``agent_id`` as its job, if any."""
    if agent_id is None:
        return None
    return await session.scalar(
        select(PolicyAttachment.policy_id).where(
            PolicyAttachment.agent_id == agent_id, PolicyAttachment.kind == AttachedAs.JOB
        )
    )


async def named_agent(p: Proposing, w: Written) -> Agent:
    """The person's agent step ``w`` names; one not named or not theirs refuses the ``propose``, and the proposing
    agent itself is refused ``access.self``."""
    if not w.step.agent:
        raise ValidationFailed(f"Step {w.i} ({w.step.kind}) needs the agent it changes.")
    agent = await p.session.scalar(
        select(Agent).where(Agent.user_id == p.principal.user_id, Agent.name == w.step.agent)
    )
    if agent is None:
        raise ValidationFailed(f"Step {w.i}: you have no agent named {w.step.agent!r}; list_agents names them.")
    if agent.id == p.agent_id:
        raise SelfTarget(f"Step {w.i}: {agent.name} is you; an agent never changes itself or its job.")
    return agent


async def _named_policy(p: Proposing, w: Written, job: uuid.UUID | None) -> AccessPolicy:
    """The policy step ``w`` names, one the person may read; the proposing agent's job is refused ``access.self``."""
    if not w.step.policy:
        raise ValidationFailed(f"Step {w.i} ({w.step.kind}) needs the policy it changes.")
    row = await p.session.scalar(
        select(AccessPolicy).where(AccessPolicy.name == w.step.policy, store.visible(p.principal))
    )
    if row is None:
        raise ValidationFailed(f"Step {w.i}: you have no policy named {w.step.policy!r}; list_policies names them.")
    if row.id == job:
        raise SelfTarget(f"Step {w.i}: {row.name} is your own job; an agent never changes itself or its job.")
    return row


def _changed_tabs(now: store.PolicyOut, given: dict[str, Any]) -> store.PolicyIn:
    """A policy's tabs as a change would make them: its tabs ``now``, each one ``given`` replaced."""
    return store.PolicyIn.model_validate(store.PolicyIn.model_validate(now.model_dump()).model_dump() | given)


async def _change_of(p: Proposing, w: Written, row: AccessPolicy) -> store.PolicyIn:
    """The tabs a ``policy.change`` step would give ``row``; a field a policy lacks, or a tab that does not fit,
    refuses the ``propose``."""
    if unknown := sorted(set(w.step.args) - set(store.PolicyIn.model_fields)):
        raise ValidationFailed(f"Step {w.i}: a policy has no {', '.join(unknown)}.")
    try:
        return _changed_tabs(await store.get_policy(p.session, p.principal, row.id), w.step.args)
    except ValidationError as error:
        raise step_refused(w.i, error) from None


async def check_policies(p: Proposing, written: list[Written]) -> None:
    """Check policy steps against the person's policies and agents as they are, and add them to the proposal.

    A tab that names what is not theirs, or a detach of a policy that is not the agent's job, is an issue on its step.
    """
    job = await _job_of(p.session, p.agent_id)
    for w in written:
        plan = Planned(w.step.kind, {}, w.args.model_dump(mode="json", exclude_unset=True) if w.args else w.step.args)
        row = None if w.step.kind == "policy.create" else await _named_policy(p, w, job)
        if row is not None:
            plan.target = {"policy": row.name, "policy_id": str(row.id)}
            plan.base = {"version": row.version}
        if row is None or w.step.kind == "policy.change":
            tabs = w.args if row is None else await _change_of(p, w, row)
            assert isinstance(tabs, store.PolicyIn)
            if row is None:
                plan.target = {"policy": tabs.name}
                taken = select(AccessPolicy.id).where(
                    AccessPolicy.owner_id == p.principal.user_id, AccessPolicy.name == tabs.name
                )
                if await p.session.scalar(taken) is not None:
                    plan.issues.append(f"You already have a policy named {tabs.name!r}.")
            elif row.builtin:
                plan.issues.append(f"{row.name} is built in; propose a new policy instead.")
            try:
                await store.check_tabs(p.session, p.principal, tabs)
            except PolicyInvalid as error:
                plan.issues.append(error.detail)
        else:
            agent = await named_agent(p, w)
            plan.target |= {"agent": agent.name, "agent_id": str(agent.id)}
            plan.base["updated_at"] = agent.updated_at.isoformat()
            attached = await _job_of(p.session, agent.id)
            if w.step.kind == "policy.attach" and attached == row.id:
                plan.issues.append(f"{row.name} is already {agent.name}'s job.")
            if w.step.kind == "policy.detach" and attached != row.id:
                plan.issues.append(f"{row.name} is not {agent.name}'s job.")
        p.planned.append(plan)


async def accept_policy(
    session: AsyncSession, ctx: Context, step: ProposalStep, _steps: list[ProposalStep]
) -> dict[str, Any]:
    """Apply a policy step as the person, through ``save_policy``, ``attach`` or ``detach``; ``Stale`` when the
    policy's version or the agent's ``updated_at`` moved since it was proposed."""
    assert ctx.record is not None  # a step is decided through its route
    principal, context = ctx.principal, ctx.record.context
    if step.kind == "policy.create":
        made = await store.save_policy(session, principal, context, store.PolicyIn.model_validate(step.args))
        return {"policy": str(made.id), "version": made.version}
    row = await session.get(AccessPolicy, uuid.UUID(step.target["policy_id"]))
    if row is None:
        raise Stale(f"The policy {step.target['policy']} is gone.")
    if row.version != step.base["version"]:
        raise Stale(f"{row.name} changed since this was proposed.")
    if step.kind == "policy.change":
        tabs = _changed_tabs(await store.get_policy(session, principal, row.id), step.args)
        saved = await store.save_policy(session, principal, context, tabs, row.id)
        return {"policy": str(saved.id), "version": saved.version}
    agent = await session.get(Agent, uuid.UUID(step.target["agent_id"]))
    if agent is None:
        raise Stale(f"The agent {step.target['agent']} is gone.")
    if agent.updated_at.isoformat() != step.base["updated_at"]:
        raise Stale(f"{agent.name} changed since this was proposed.")
    apply = store.attach if step.kind == "policy.attach" else store.detach
    await apply(session, principal, context, row.id, agent_id=agent.id)
    return {"policy": str(row.id), "agent": str(agent.id)}


async def check_cap(p: Proposing, written: list[Written]) -> None:
    """Check ``cap.attach`` steps: the policy and the person's connection by name; a connection that has a cap already
    is an issue on its step."""
    for w in written:
        policy = await _named_policy(p, w, None)
        if not w.step.connection:
            raise ValidationFailed(f"Step {w.i} ({w.step.kind}) needs the connection it caps.")
        connection = await p.session.scalar(
            select(Connection).where(Connection.owner_id == p.principal.user_id, Connection.name == w.step.connection)
        )
        if connection is None:
            raise ValidationFailed(f"Step {w.i}: you have no connection named {w.step.connection!r}.")
        target = {
            "policy": policy.name,
            "policy_id": str(policy.id),
            "connection": connection.name,
            "connection_id": str(connection.id),
        }
        plan = Planned(w.step.kind, target, {}, base={"version": policy.version})
        if await attached(p.session, connection_id=connection.id) is not None:
            plan.issues.append(f"{connection.name} has a cap already.")
        p.planned.append(plan)


async def accept_cap(
    session: AsyncSession, ctx: Context, step: ProposalStep, _steps: list[ProposalStep]
) -> dict[str, Any]:
    """Attach the policy as the connection's cap, as the person, through ``attach`` (a fresh sign-in when the LLM is
    Cloud); ``Stale`` when the policy changed, or the connection has a cap now."""
    assert ctx.record is not None  # a step is decided through its route
    row = await session.get(AccessPolicy, uuid.UUID(step.target["policy_id"]))
    if row is None:
        raise Stale(f"The policy {step.target['policy']} is gone.")
    if row.version != step.base["version"]:
        raise Stale(f"{row.name} changed since this was proposed.")
    connection = await session.get(Connection, uuid.UUID(step.target["connection_id"]))
    if connection is None:
        raise Stale(f"The connection {step.target['connection']} is gone.")
    if await attached(session, connection_id=connection.id) is not None:
        raise Stale(f"{connection.name} has a cap now.")
    await store.attach(session, ctx.principal, ctx.record.context, row.id, connection_id=connection.id)
    return {"policy": str(row.id), "connection": str(connection.id)}


kind(
    "cap.attach",
    None,
    None,
    "none: names the policy and the connection it becomes the cap of",
    check_cap,
    accept_cap,
    graph=False,
)


TABS = "{name, note?, models?: [{graph, model, default_level}], fields?: [{graph, target, level}], records?}"
for name, args, hint in (
    ("policy.create", store.PolicyIn, f"the new policy's tabs {TABS}"),
    ("policy.change", None, f"the tabs to change, each whole as it would be {TABS}; a tab left out stays"),
    ("policy.attach", None, "none: names the policy and the agent it becomes the job of"),
    ("policy.detach", None, "none: names the policy and the agent whose job it stops being"),
):
    kind(name, ACCESS_PROPOSE, args, hint, check_policies, accept_policy, graph=False)
