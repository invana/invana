"""Service layer for agents — the roster, the lifecycle, and lineage."""

from __future__ import annotations

import copy
from http import HTTPStatus

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from invana.apps.agents.models import Agent, AgentKind, AgentLifetime, AgentStatus
from invana.apps.agents.registry import SEEDED_AGENTS, SURFACE_DEFAULT_AGENT
from invana.apps.agents.schemas import (
    AgentCreate,
    AgentEdge,
    AgentLineageResponse,
    AgentNode,
    AgentUpdate,
    RetirePreview,
)
from invana.apps.agents.store import AgentStore
from invana.apps.graphs.models import Graph
from invana.apps.llm_providers.models import LLMProvider
from invana.apps.work.models import OPEN_TASK_STATUSES, Task, TaskStatus
from invana.core.auth.models import User
from invana.core.events import actions
from invana.core.events.models import ActorKind
from invana.core.events.services import current_trace_id, diff_changed_fields, emit_event

_UPDATABLE = ["name", "description", "instructions", "workflow_spec", "llm_config_id", "skill_ids", "budget", "policy"]


# ── Seeding ──────────────────────────────────────────────────────────────────


async def seed_agents(session: AsyncSession, *, graph: Graph) -> list[Agent]:
    """Give a graph the agents it is born with, idempotently.

    Called at graph creation and again on the first read of the roster, so an
    graph created before agents existed grows them the moment it is looked at
    rather than needing a data migration to be re-run.
    """
    store = AgentStore()
    default_llm = (
        await session.execute(
            select(LLMProvider).where(LLMProvider.graph_id == graph.id, LLMProvider.is_default.is_(True))
        )
    ).scalar_one_or_none()

    created: list[Agent] = []
    for seeded in SEEDED_AGENTS:
        existing = await store.get_by_key(session, graph_id=graph.id, key=seeded.key)
        if existing is not None:
            # Keep a seeded agent's binding fresh when the graph's default
            # provider changes; an authored agent keeps whatever it was given.
            if existing.llm_config_id is None and default_llm is not None:
                existing.llm_config_id = default_llm.id
            continue
        agent = Agent(
            graph_id=graph.id,
            key=seeded.key,
            name=seeded.name,
            description=seeded.description,
            kind=AgentKind.seeded.value,
            instructions=seeded.instructions,
            workflow_spec=copy.deepcopy(seeded.workflow_spec),
            # Delegation's bounds — depth, fan-out — travel with the agent that
            # may delegate, and the interpreter reads them from here (DG2).
            budget=copy.deepcopy(seeded.budget),
            llm_config_id=default_llm.id if default_llm else None,
            created_by_kind="system",
        )
        await store.add(session, agent)
        created.append(agent)
        if seeded.default and not graph.default_agent_id:
            graph.default_agent_id = agent.id
    if graph.default_agent_id is None:
        explorer = await store.get_by_key(session, graph_id=graph.id, key="explorer")
        if explorer is not None:
            graph.default_agent_id = explorer.id
    return created


async def default_agent_for_surface(session: AsyncSession, *, graph: Graph, surface: str) -> Agent | None:
    """Which agent a new session on this surface binds (docs/for-developers/modules/agents/spec.md).

    Explorer takes the graph's default so an owner can re-point it; Modeller
    always takes the seeded modeller, because a modeller session that plans
    graph queries is not a modeller session.
    """
    store = AgentStore()
    key = SURFACE_DEFAULT_AGENT.get(surface, "explorer")
    if key == "explorer" and graph.default_agent_id:
        agent = await store.get(session, graph.default_agent_id)
        if agent is not None and agent.graph_id == graph.id and agent.is_available:
            return agent
    return await store.get_by_key(session, graph_id=graph.id, key=key)


# ── Reads ────────────────────────────────────────────────────────────────────


async def list_agents(
    session: AsyncSession,
    *,
    graph: Graph,
    include_ephemeral: bool = False,
    include_retired: bool = False,
) -> list[Agent]:
    await seed_agents(session, graph=graph)
    return await AgentStore().list_for_graph(
        session, graph.id, include_ephemeral=include_ephemeral, include_retired=include_retired
    )


async def get_or_404(session: AsyncSession, *, agent_id: str, graph_id: str) -> Agent:
    agent = await AgentStore().get(session, agent_id)
    if agent is None or agent.graph_id != graph_id:
        raise HTTPException(status_code=HTTPStatus.NOT_FOUND, detail="Agent not found.")
    return agent


async def require_available(session: AsyncSession, *, agent_id: str, graph_id: str) -> Agent:
    """The guard every path that opens a thinking runs first.

    A paused or retired agent is not an error in the abstract — it is a state
    the user can fix — so the 409 says which one it is and the composer offers
    the picker (docs/for-developers/modules/agents/spec.md, docs/for-developers/modules/work/spec.md J1's *blocked*
    seam).
    """
    agent = await get_or_404(session, agent_id=agent_id, graph_id=graph_id)
    if not agent.is_available:
        raise HTTPException(
            status_code=HTTPStatus.CONFLICT,
            detail=f"'{agent.name}' is {agent.status}. Pick another agent, or resume this one.",
        )
    return agent


# ── Writes ───────────────────────────────────────────────────────────────────


async def create_agent(session: AsyncSession, *, graph: Graph, payload: AgentCreate, actor: User) -> Agent:
    spec = payload.workflow_spec
    if spec is None and payload.envelope_from:
        seeded = next((s for s in SEEDED_AGENTS if s.key == payload.envelope_from), None)
        if seeded is None:
            raise HTTPException(
                status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
                detail=f"No seeded agent named '{payload.envelope_from}' to copy an envelope from.",
            )
        spec = copy.deepcopy(seeded.workflow_spec)

    agent = Agent(
        graph_id=graph.id,
        name=payload.name,
        description=payload.description,
        instructions=payload.instructions,
        kind=AgentKind.authored.value,
        workflow_spec=spec or {},
        llm_config_id=payload.llm_config_id,
        skill_ids=list(payload.skill_ids),
        budget=payload.budget,
        policy=payload.policy,
        created_by_kind="user",
        created_by_id=actor.id,
    )
    try:
        await AgentStore().add(session, agent)
    except IntegrityError as exc:
        raise HTTPException(
            status_code=HTTPStatus.CONFLICT,
            detail=f"An agent named '{payload.name}' already exists in this graph.",
        ) from exc
    await emit_event(
        session,
        action=actions.AGENT_CREATE,
        target_kind=actions.TARGET_AGENT,
        target_id=agent.id,
        graph_id=graph.id,
        actor_id=actor.id,
        details={"name": agent.name, "kind": agent.kind},
        trace_id=current_trace_id(),
    )
    return agent


async def update_agent(session: AsyncSession, *, agent: Agent, payload: AgentUpdate, actor: User) -> Agent:
    if agent.kind == AgentKind.seeded.value and payload.name is not None and payload.name != agent.name:
        # Seeded agents are addressed by key elsewhere; renaming one silently
        # breaks nothing, but it does make the trace harder to read across
        # graphes. Everything else about a seeded agent is editable.
        raise HTTPException(status_code=HTTPStatus.CONFLICT, detail="A seeded agent cannot be renamed.")

    before = {f: getattr(agent, f) for f in _UPDATABLE}
    for field in _UPDATABLE:
        value = getattr(payload, field)
        if value is not None:
            setattr(agent, field, value)
    after = {f: getattr(agent, f) for f in _UPDATABLE}
    changed = diff_changed_fields(before, after, fields=_UPDATABLE)
    if changed:
        # The version is what a thinking records, so it has to move whenever
        # anything about *how this agent thinks* moves.
        agent.version += 1
        try:
            await session.flush()
        except IntegrityError as exc:
            raise HTTPException(
                status_code=HTTPStatus.CONFLICT,
                detail=f"An agent named '{agent.name}' already exists in this graph.",
            ) from exc
        await emit_event(
            session,
            action=actions.AGENT_UPDATE,
            target_kind=actions.TARGET_AGENT,
            target_id=agent.id,
            graph_id=agent.graph_id,
            actor_id=actor.id,
            details={"name": agent.name, "changed": changed, "version": agent.version},
            trace_id=current_trace_id(),
        )
    return agent


async def set_status(session: AsyncSession, *, agent: Agent, status: AgentStatus, actor: User) -> Agent:
    """Pause / resume. Retiring goes through :func:`retire_agent`."""
    agent.status = status.value
    if status is AgentStatus.paused:
        await _block_open_tasks(session, agent=agent, reason=f"'{agent.name}' is paused")
    await emit_event(
        session,
        action=actions.AGENT_PAUSE if status is AgentStatus.paused else actions.AGENT_RESUME,
        target_kind=actions.TARGET_AGENT,
        target_id=agent.id,
        graph_id=agent.graph_id,
        actor_id=actor.id,
        details={"name": agent.name},
        trace_id=current_trace_id(),
    )
    return agent


async def retire_preview(session: AsyncSession, *, agent: Agent) -> RetirePreview:
    """What the confirm dialog has to name before anything happens."""
    from invana.apps.sessions.models import Session as ChatSession

    tasks = await _open_tasks(session, agent=agent)
    sessions = (await session.execute(select(ChatSession.id).where(ChatSession.agent_id == agent.id))).scalars().all()
    return RetirePreview(
        agent_id=agent.id,
        open_task_ids=[t.id for t in tasks],
        open_task_titles=[t.title for t in tasks],
        session_count=len(sessions),
    )


async def retire_agent(
    session: AsyncSession,
    *,
    agent: Agent,
    actor: User,
    reassign_to_kind: str | None = None,
    reassign_to_id: str | None = None,
) -> Agent:
    """Retire, not delete. **The row stays** so lineage and every trace row
    still resolve to a name (docs/for-developers/modules/work/spec.md)."""
    agent.status = AgentStatus.retired.value
    tasks = await _open_tasks(session, agent=agent)
    for task in tasks:
        if reassign_to_kind and reassign_to_id:
            task.assignee_kind = reassign_to_kind
            task.assignee_id = reassign_to_id
            task.status = TaskStatus.assigned.value
            task.blocked_reason = None
        else:
            task.status = TaskStatus.blocked.value
            task.blocked_reason = f"'{agent.name}' was retired"
    await emit_event(
        session,
        action=actions.AGENT_RETIRE,
        target_kind=actions.TARGET_AGENT,
        target_id=agent.id,
        graph_id=agent.graph_id,
        actor_id=actor.id,
        details={
            "name": agent.name,
            "open_tasks": [t.id for t in tasks],
            "reassigned_to": reassign_to_id,
        },
        trace_id=current_trace_id(),
    )
    return agent


async def delete_agent(session: AsyncSession, *, agent: Agent, actor: User) -> None:
    """Hard delete — allowed only for an agent that has never thought.

    Anything else would leave the trace pointing at nothing, so it retires
    instead and the caller is told which.
    """
    from invana.thinking.models import Thinking

    if agent.kind == AgentKind.seeded.value:
        raise HTTPException(status_code=HTTPStatus.CONFLICT, detail="A seeded agent cannot be deleted. Retire it.")
    thought = (
        await session.execute(select(Thinking.id).where(Thinking.agent_id == agent.id).limit(1))
    ).scalar_one_or_none()
    if thought is not None:
        raise HTTPException(
            status_code=HTTPStatus.CONFLICT,
            detail=f"'{agent.name}' has already thought; retire it instead so its trace still resolves.",
        )
    name, graph_id, agent_id = agent.name, agent.graph_id, agent.id
    await AgentStore().delete(session, agent)
    await emit_event(
        session,
        action=actions.AGENT_DELETE,
        target_kind=actions.TARGET_AGENT,
        target_id=agent_id,
        graph_id=graph_id,
        actor_id=actor.id,
        details={"name": name},
        trace_id=current_trace_id(),
    )


async def set_default_agent(session: AsyncSession, *, graph: Graph, agent: Agent, actor: User) -> Graph:
    if not agent.is_available:
        raise HTTPException(
            status_code=HTTPStatus.CONFLICT,
            detail=f"'{agent.name}' is {agent.status}; a paused or retired agent cannot be the default.",
        )
    graph.default_agent_id = agent.id
    await emit_event(
        session,
        action=actions.AGENT_SET_DEFAULT,
        target_kind=actions.TARGET_AGENT,
        target_id=agent.id,
        graph_id=graph.id,
        actor_id=actor.id,
        details={"name": agent.name},
        trace_id=current_trace_id(),
    )
    return graph


async def retire_ephemeral_for_task(session: AsyncSession, *, task_id: str, graph_id: str) -> None:
    """Close out the agents a task's thinkings spawned (docs/for-developers/modules/work/spec.md).

    An ephemeral agent exists for the task it was spawned for; when that task
    closes it is retired automatically, hidden from the roster, and still fully
    present in lineage and the trace.
    """
    from invana.thinking.models import Thinking

    thinking_ids = (await session.execute(select(Thinking.id).where(Thinking.task_id == task_id))).scalars().all()
    if not thinking_ids:
        return
    agents = (
        (
            await session.execute(
                select(Agent).where(
                    Agent.graph_id == graph_id,
                    Agent.lifetime == AgentLifetime.ephemeral.value,
                    Agent.status != AgentStatus.retired.value,
                    Agent.spawned_in_thinking_id.in_(list(thinking_ids)),
                )
            )
        )
        .scalars()
        .all()
    )
    for agent in agents:
        agent.status = AgentStatus.retired.value


# ── Lineage ──────────────────────────────────────────────────────────────────


async def lineage(session: AsyncSession, *, agent: Agent) -> AgentLineageResponse:
    """Ancestors, descendants, and the people and tasks around them.

    The first canvas kind whose nodes are **not all the same thing**
    (docs/for-developers/modules/explore/features/selection-and-the-panel.md): agents, people and tasks share one
    drawing, which is why
    a click has to branch on the node's kind.
    """
    store = AgentStore()
    nodes: dict[str, AgentNode] = {}
    edges: list[AgentEdge] = []

    def add_agent(a: Agent) -> None:
        nodes[a.id] = AgentNode(
            id=a.id,
            kind="agent",
            label=a.name,
            agent_kind=a.kind,
            status=a.status,
            lifetime=a.lifetime,
        )

    add_agent(agent)

    # Up the parent chain, then down through every descendant.
    node: Agent | None = agent
    seen_up: set[str] = set()
    while node is not None and node.parent_agent_id and node.parent_agent_id not in seen_up:
        seen_up.add(node.parent_agent_id)
        parent = await store.get(session, node.parent_agent_id)
        if parent is None:
            break
        add_agent(parent)
        edges.append(
            AgentEdge(
                id=f"spawn:{parent.id}:{node.id}",
                source=parent.id,
                target=node.id,
                kind="spawned",
                label="spawned",
            )
        )
        node = parent

    frontier = [agent]
    while frontier:
        current = frontier.pop()
        for child in await store.children(session, current.id):
            if child.id in nodes:
                continue
            add_agent(child)
            edges.append(
                AgentEdge(
                    id=f"spawn:{current.id}:{child.id}",
                    source=current.id,
                    target=child.id,
                    kind="spawned",
                    label="spawned",
                )
            )
            frontier.append(child)

    # The person who authored the root, and the tasks these agents worked. A
    # person node is inert on the canvas — MVP has no person surface — but it
    # is what makes "who set this in motion" legible at a glance.
    for a in list(nodes.values()):
        source_agent = await store.get(session, a.id)
        if source_agent is None or source_agent.created_by_kind != "user" or not source_agent.created_by_id:
            continue
        user = await session.get(User, source_agent.created_by_id)
        if user is None:
            continue
        if user.id not in nodes:
            nodes[user.id] = AgentNode(id=user.id, kind="user", label=user.username)
        edges.append(
            AgentEdge(
                id=f"authored:{user.id}:{a.id}",
                source=user.id,
                target=a.id,
                kind="authored",
                label="authored",
            )
        )

    agent_ids = [a.id for a in nodes.values() if a.kind == "agent"]
    tasks = (
        (await session.execute(select(Task).where(Task.graph_id == agent.graph_id, Task.assignee_id.in_(agent_ids))))
        .scalars()
        .all()
    )
    for task in tasks:
        nodes[task.id] = AgentNode(id=task.id, kind="task", label=task.title, status=task.status)
        edges.append(
            AgentEdge(
                id=f"assigned:{task.assignee_id}:{task.id}",
                source=task.assignee_id or "",
                target=task.id,
                kind="assigned",
                label="assigned",
            )
        )

    return AgentLineageResponse(agent_id=agent.id, nodes=list(nodes.values()), edges=edges)


# ── Helpers ──────────────────────────────────────────────────────────────────


async def _open_tasks(session: AsyncSession, *, agent: Agent) -> list[Task]:
    stmt = select(Task).where(
        Task.graph_id == agent.graph_id,
        Task.assignee_kind == "agent",
        Task.assignee_id == agent.id,
        Task.status.in_([s.value for s in OPEN_TASK_STATUSES]),
    )
    return list((await session.execute(stmt)).scalars().all())


async def _block_open_tasks(session: AsyncSession, *, agent: Agent, reason: str) -> None:
    for task in await _open_tasks(session, agent=agent):
        if task.status != TaskStatus.review.value:
            task.status = TaskStatus.blocked.value
            task.blocked_reason = reason


def agent_actor(agent: Agent) -> dict:
    """The kwargs every event an agent emits carries.

    ``actor_name`` is snapshotted into ``details`` so a *deleted* agent still
    reads by name — the audit convention (docs/for-developers/modules/operate/features/audit-and-activity.md), applied
    to the new principal kind.
    """
    return {
        "actor_kind": ActorKind.agent,
        "actor_id": agent.id,
        "details": {"actor_name": agent.name},
    }
