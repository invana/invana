"""``agents.read``: the person's agents and their runs, read as the person; and ``agents.propose``: the proposal
kinds that make and change an agent.

Each tool calls the function its route in ``/api/agents`` calls, so an agent or a run is only ever the person's own.
A run is answered by its steps' lines and refusals, never its questions or answers, which may hold a record's value::

    result = await call(run, "read_run", {"run": "0193…"})
    result.text     # {"agent": "Explore", "state": "answered", "steps": [{"kind": "llm", "line": "…"}], ...}

An ``agent.change`` step names its agent and keeps its ``updated_at``: moved by accept, the step is stale. Accepting
calls ``save_agent`` as the person, with a fresh sign-in where the route needs one. A step on the proposing agent
itself is refused ``access.self``::

    {"kind": "agent.change", "agent": "Records finder", "args": {"instructions": "Find records by name."}}

``opening`` is the person's agents as the Agents assistant's prompt starts with them.
"""

import uuid
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.ai import agents
from invana.backend.ai.proposals import Planned, ProposalStep, Proposing, Stale, Written, step_refused
from invana.backend.ai.tools.access import named_agent
from invana.backend.ai.tools.registry import SKILLS, Text, ToolResult, ToolRun, as_json, kind, skill, tool
from invana.backend.core.errors import NotFound, ValidationFailed

if TYPE_CHECKING:
    from invana.backend.ai.runtime import Context

AGENTS_READ = skill("agents.read", "Read agents")
AGENTS_PROPOSE = skill("agents.propose", "Propose agents")

RUNS = 20  # runs list_runs answers by default
STEPS_SHOWN = 60  # steps read_run answers; the rest are counted


def _agent_line(a: agents.AgentOut) -> dict[str, object]:
    """An agent as the LLM reads it: name, built-in, skills, job, LLM, runs in 30 days and the last run."""
    out: dict[str, object] = {
        "name": a.name,
        "skills": a.skills,
        "job": a.job.name if a.job else None,
        "llm": f"{a.connection} · {a.llm}" if a.llm else "the person's assistant default",
        "runs_30_days": a.runs,
        "last_run_at": a.last_run_at.isoformat() if a.last_run_at else None,
    }
    return ({"built_in": a.builtin_key} if a.builtin_key else {}) | out


class NoArguments(BaseModel):  # a tool that takes none
    pass


@tool("list_agents", AGENTS_READ, "The person's agents: each one's skills, job, LLM, runs in 30 days and last run.")
async def list_agents(run: ToolRun, _: NoArguments) -> ToolResult:
    """Every agent of the person's, the built-ins first."""
    async with run.database.session() as session:
        found = await agents.list_agents(session, run.principal, run.settings)
    return ToolResult(as_json({"agents": [_agent_line(a) for a in found]}), result=f"{len(found)} agents")


class AgentName(BaseModel):
    agent: Text


@tool(
    "read_agent",
    AGENTS_READ,
    "One of the person's agents: its instructions, skills, job, LLM and fallback, and the limits in effect.",
)
async def read_agent(run: ToolRun, args: AgentName) -> ToolResult:
    """One agent, as its page shows it."""
    async with run.database.session() as session:
        agent_id = await session.scalar(
            select(agents.Agent.id).where(
                agents.Agent.user_id == run.principal.user_id, agents.Agent.name == args.agent
            )
        )
        if agent_id is None:
            raise NotFound(f"You have no agent named {args.agent!r}; list_agents names them.")
        a = await agents.get_agent(session, run.principal, run.settings, agent_id)
    answer = _agent_line(a) | {
        "instructions": a.instructions,
        "fallback": f"{a.fallback_connection} · {a.fallback_llm}" if a.fallback_llm else None,
        "limits": a.in_effect.model_dump(),
        "refused_runs_since_its_llm": a.refused_runs_since,
    }
    return ToolResult(as_json(answer))


class ListRuns(BaseModel):
    agent: Text | None = None
    status: Literal["running", "answered", "stopped", "failed", "refused"] | None = None
    source: agents.RunSource | None = None
    limit: int = Field(default=RUNS, ge=1, le=50)


@tool(
    "list_runs",
    AGENTS_READ,
    "The person's runs, newest first: agent, Graph, how it started, state, steps, refused steps and tokens.",
)
async def list_runs(run: ToolRun, args: ListRuns) -> ToolResult:
    """The runs as the Agents product's Runs lists them, without their titles (a title is a question)."""
    async with run.database.session() as session:
        agent_id = None
        if args.agent:
            agent_id = await session.scalar(
                select(agents.Agent.id).where(
                    agents.Agent.user_id == run.principal.user_id, agents.Agent.name == args.agent
                )
            )
            if agent_id is None:
                raise NotFound(f"You have no agent named {args.agent!r}; list_agents names them.")
        page = await agents.list_runs(
            session, run.principal, agent_id=agent_id, status=args.status, source=args.source, limit=args.limit
        )
    keep = {"id", "agent", "graph", "source", "llm", "state", "steps", "refused", "tokens", "created_at"}
    found = [r.model_dump(mode="json", include=keep) for r in page.runs]
    return ToolResult(as_json({"runs": found, "total": page.total}), result=f"{page.total:,} runs")


class RunId(BaseModel):
    run: Text


@tool(
    "read_run",
    AGENTS_READ,
    "One run: its agent, job and cap, its turns' states and limits, and each step in a line with its refusal.",
)
async def read_run(run: ToolRun, args: RunId) -> ToolResult:
    """One run by its id, as its page shows it; never what was asked or answered."""
    try:
        run_id = uuid.UUID(args.run)
    except ValueError:
        raise ValidationFailed(f"{args.run!r} is not a run id; list_runs answers them.") from None
    async with run.database.session() as session:
        r = await agents.get_run(session, run.principal, run_id)
    answer = r.model_dump(
        mode="json",
        include={"agent", "graph", "source", "llm", "state", "steps", "refused", "tokens", "by_kind", "took_ms"},
    ) | {
        "job": r.job.name if r.job else None,
        "cap": r.cap.name if r.cap else None,
        "turns": [{"n": t.n, "state": t.state, "limit": t.limit, "took_ms": t.took_ms} for t in r.turns],
        "steps": [
            {"kind": s.kind.value, "line": s.line} | ({"refusal": s.refusal} if s.refusal else {})
            for s in r.run_steps[:STEPS_SHOWN]
        ],
    }
    if len(r.run_steps) > STEPS_SHOWN:
        answer["more_steps"] = len(r.run_steps) - STEPS_SHOWN
    return ToolResult(as_json(answer), result=f"{len(r.run_steps)} steps")


async def opening(run: ToolRun) -> str:
    """The person's agents as the Agents assistant's prompt starts with them: each by name, with its job and last
    run."""
    async with run.database.session() as session:
        found = await agents.list_agents(session, run.principal, run.settings)
    lines = ["Your agents:"]
    for a in found:
        job = f"job {a.job.name}" if a.job else "no job, sees nothing"
        last = f"last run {a.last_run_at:%Y-%m-%d %H:%M}" if a.last_run_at else "never run"
        lines.append(f"- {a.name}{' (built in)' if a.builtin_key else ''}: {job}; {last}")
    return "\n".join(lines)


def _changed(agent: agents.Agent, given: dict[str, Any]) -> agents.AgentIn:
    """An agent as a change would save it: its fields now, each one ``given`` replaced."""
    now = agents.AgentIn.model_validate(agent, from_attributes=True).model_dump(mode="json")
    return agents.AgentIn.model_validate(now | given)


async def check_agents(p: Proposing, written: list[Written]) -> None:
    """Check agent steps against the person's agents as they are, and add them to the proposal.

    A name another of their agents holds, or a skill that is not one, is an issue on its step; a field an agent lacks
    refuses the ``propose``.
    """
    for w in written:
        if w.step.kind == "agent.create":
            assert isinstance(w.args, agents.AgentIn)
            data, agent = w.args, None
            plan = Planned(w.step.kind, {"agent": data.name}, data.model_dump(mode="json", exclude_unset=True))
        else:
            agent = await named_agent(p, w)
            if unknown := sorted(set(w.step.args) - set(agents.AgentIn.model_fields)):
                raise ValidationFailed(f"Step {w.i}: an agent has no {', '.join(unknown)}.")
            try:
                data = _changed(agent, w.step.args)
            except ValidationError as error:
                raise step_refused(w.i, error) from None
            target = {"agent": agent.name, "agent_id": str(agent.id)}
            plan = Planned(w.step.kind, target, w.step.args, {"updated_at": agent.updated_at.isoformat()})
        named = select(agents.Agent.id).where(
            agents.Agent.user_id == p.principal.user_id, agents.Agent.name == data.name
        )
        if (holder := await p.session.scalar(named)) is not None and (agent is None or holder != agent.id):
            plan.issues.append(f"You already have an agent named {data.name!r}.")
        if unknown := [s for s in data.skills or [] if s not in SKILLS]:
            plan.issues.append(f"{', '.join(unknown)} is not a skill; the skills are {', '.join(SKILLS)}.")
        p.planned.append(plan)


async def accept_agent(
    session: AsyncSession, ctx: Context, step: ProposalStep, _steps: list[ProposalStep]
) -> dict[str, Any]:
    """Apply an agent step as the person, through ``save_agent``; ``Stale`` when the agent's ``updated_at`` moved
    since it was proposed."""
    if step.kind == "agent.create":
        data = agents.AgentIn.model_validate(step.args)
        made = await agents.save_agent(session, ctx.pool, ctx.principal, ctx.settings, data)
        return {"agent": str(made.id)}
    agent = await session.get(agents.Agent, uuid.UUID(step.target["agent_id"]))
    if agent is None:
        raise Stale(f"The agent {step.target['agent']} is gone.")
    if agent.updated_at.isoformat() != step.base["updated_at"]:
        raise Stale(f"{agent.name} changed since this was proposed.")
    saved = await agents.save_agent(
        session, ctx.pool, ctx.principal, ctx.settings, _changed(agent, step.args), agent.id
    )
    return {"agent": str(saved.id)}


kind(
    "agent.create",
    AGENTS_PROPOSE,
    agents.AgentIn,
    "{name, instructions?, skills?}; it sees nothing until a policy is attached as its job",
    check_agents,
    accept_agent,
    graph=False,
)
kind(
    "agent.change",
    AGENTS_PROPOSE,
    None,
    "the fields to change: name, instructions, skills, max_steps, max_tokens, max_run_tokens",
    check_agents,
    accept_agent,
    graph=False,
)
