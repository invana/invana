"""Opening, resuming, re-running and reading thinkings
(docs/for-developers/modules/ask/features/streaming-and-the-workflow.md).

These write the rows a run needs **before** the runtime starts (the route
commits, then submits), so a subscriber that connects immediately sees the plan
— the queued step rows — from the record. Nothing here executes a task.
"""

from __future__ import annotations

from http import HTTPStatus

from fastapi import HTTPException
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from invana.apps.agents.managers import AgentManager
from invana.apps.agents.models import Agent
from invana.apps.graphs.models import Graph
from invana.apps.llm_providers.querysets import LLMProviderQuerySet
from invana.apps.sessions.managers import SessionManager
from invana.apps.sessions.models import (
    Session,
    SessionMessage,
    SessionMessageRole,
    SessionMessageStatus,
    SessionSurface,
)
from invana.apps.sessions.querysets import SessionMessageQuerySet
from invana.apps.sessions.schemas import SendMessage
from invana.apps.sessions.transcript import _title_from_text
from invana.apps.work.models import Task
from invana.apps.workflows.models import Workflow as LibraryWorkflow
from invana.core.events import actions
from invana.core.events.models import ActorKind
from invana.core.events.services import current_trace_id, emit_event
from invana.core.settings import settings
from invana.runtime.models import StepStatus, Thinking, ThinkingStatus, ThinkingStep, Thought, TriggeredBy
from invana.runtime.planning import opening_for
from invana.runtime.querysets import ThinkingQuerySet
from invana.runtime.workflows import MODELLER_GENERATE, NL_QUERY, QL_QUERY, WORKFLOWS, Workflow


def stream_url(username: str, graph_slug: str, thinking_id: str) -> str:
    return f"/api/v1/u/{username}/{graph_slug}/thinkings/{thinking_id}/stream"


def _queue_steps(db: AsyncSession, th: Thinking, message_id: str, wf: Workflow, *, start: int = 0) -> None:
    for i in range(start, len(wf.steps)):
        step = wf.steps[i]
        db.add(
            ThinkingStep(
                thinking_id=th.id,
                message_id=message_id,
                seq=i,
                step_id=step.task_key,
                task_key=step.task_key,
                label=step.label,
                attempt=1,
                status=StepStatus.queued.value,
            )
        )


def _queue_opening(db: AsyncSession, th: Thinking, message_id: str | None, opening) -> None:
    """The rows a thinking opens with.

    For a static agent that is the whole workflow, before any LLM call. For a
    planning one it is *Understand* and *Plan* alone — the rest appear when the
    plan lands, which is the difference the user actually sees (docs/for-developers/modules/agents/spec.md).
    """
    for i, step in enumerate(opening.steps):
        db.add(
            ThinkingStep(
                thinking_id=th.id,
                message_id=message_id,
                seq=i,
                step_id=step.id,
                task_key=step.task,
                label=step.label,
                args=step.args or None,
                attempt=1,
                status=StepStatus.queued.value,
            )
        )


async def _next_attempt(db: AsyncSession, thinking_id: str, seq: int) -> int:
    prior = (
        (
            await db.execute(
                select(ThinkingStep.attempt)
                .where(ThinkingStep.thinking_id == thinking_id, ThinkingStep.seq == seq)
                .order_by(ThinkingStep.attempt.desc())
            )
        )
        .scalars()
        .first()
    )
    return (prior or 0) + 1


async def _prune(db: AsyncSession, graph_id: str) -> None:
    """Keep the newest ``INVANA_THINKING_HISTORY_LIMIT`` thinkings per graph
    (docs/for-developers/modules/ask/spec.md)."""
    limit = settings.thinking_history_limit
    if limit <= 0:
        return
    keep = select(Thinking.id).where(Thinking.graph_id == graph_id).order_by(Thinking.queued_at.desc()).limit(limit)
    await db.execute(delete(Thinking).where(Thinking.graph_id == graph_id, Thinking.id.not_in(keep)))


async def open_turn(
    db: AsyncSession,
    *,
    sess: Session,
    graph: Graph,
    payload: SendMessage,
    actor_id: str,
) -> tuple[SessionMessage, SessionMessage, Thinking]:
    """Record the ask: user + assistant rows, the Thought, a queued Thinking and its step rows.

    Config failures (no provider, query mode on a modeller session) raise before
    anything is written, exactly as the synchronous path did.
    """
    is_modeller = sess.surface == SessionSurface.modeller
    if is_modeller and payload.mode == "ql":
        raise HTTPException(
            status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
            detail="Modeller sessions author a model — query mode isn't available here.",
        )

    # **The agent decides the provider** (docs/for-developers/modules/agents/spec.md). The composer no longer
    # sends one; a session bound before agents existed falls back to its
    # surface's seeded agent rather than failing.
    agent = await _session_agent(db, sess=sess, graph=graph)
    needs_provider = is_modeller or payload.mode == "nl"
    provider = (
        await _agent_provider(db, agent=agent, graph_id=graph.id, fallback_id=payload.llm_provider_id)
        if needs_provider
        else None
    )
    opening = opening_for(agent, ask_kind=payload.mode) if agent is not None else None
    wf = MODELLER_GENERATE if is_modeller else (NL_QUERY if payload.mode == "nl" else QL_QUERY)

    store = SessionMessageQuerySet()
    user_seq = await store.next_seq(db, session_id=sess.id)
    user_msg = SessionMessage(session_id=sess.id, seq=user_seq, role=SessionMessageRole.user, content=payload.content)
    assistant_msg = SessionMessage(
        session_id=sess.id,
        seq=user_seq + 1,
        role=SessionMessageRole.assistant,
        content="Generating model…" if is_modeller else "Running query…",
        status=SessionMessageStatus.running,
        mode="nl" if is_modeller else payload.mode,
        timeout_s=payload.timeout_s,
    )
    await store.add(db, user_msg)
    await store.add(db, assistant_msg)

    thought = Thought(
        graph_id=graph.id,
        session_id=sess.id,
        message_id=user_msg.id,
        author_id=actor_id,
        kind="nl" if is_modeller else payload.mode,
        body=payload.content,
        params={
            "language": payload.language.value if payload.language else None,
            "llm_provider_id": provider.id if provider else None,
            "timeout_s": payload.timeout_s,
            "parameters": payload.parameters,
        },
    )
    db.add(thought)
    await db.flush()
    th = Thinking(
        thought_id=thought.id,
        graph_id=graph.id,
        workflow_key=wf.key,
        assistant_message_id=assistant_msg.id,
        agent_id=agent.id if agent else None,
        agent_version=agent.version if agent else None,
        triggered_by=TriggeredBy.user.value,
        on_behalf_of_user_id=actor_id,
    )
    db.add(th)
    await db.flush()
    assistant_msg.thinking_id = th.id
    if opening is not None:
        _queue_opening(db, th, assistant_msg.id, opening)
    else:
        _queue_steps(db, th, assistant_msg.id, wf)

    sess.message_count += 2
    sess.last_status = assistant_msg.status
    if not sess.title:
        sess.title = _title_from_text(payload.content)
    await _prune(db, graph.id)
    await db.flush()
    return user_msg, assistant_msg, th


async def _session_agent(db: AsyncSession, *, sess: Session, graph: Graph) -> Agent | None:
    """The agent this thread thinks through, and the guard that goes with it.

    A paused or retired agent is a 409, not a silent fallback: running the ask
    through a different mind than the header names would be the worst possible
    resolution of the conflict (docs/for-developers/modules/agents/spec.md).
    """
    surface = sess.surface.value if isinstance(sess.surface, SessionSurface) else str(sess.surface)
    if sess.agent_id:
        return await AgentManager().require_available(db, agent_id=sess.agent_id, graph_id=graph.id)
    agent = await AgentManager().default_agent_for_surface(db, graph=graph, surface=surface)
    if agent is not None:
        # Bind it now, so the header and the next ask agree.
        sess.agent_id = agent.id
    return agent


async def _agent_provider(db: AsyncSession, *, agent: Agent | None, graph_id: str, fallback_id: str | None):
    """The LLM the agent carries — provider *and* model, in one row.

    ``fallback_id`` covers the pre-agent request shape and an agent that has no
    provider bound yet; the 422 it raises is the one that routes the user to
    Settings → LLMs.
    """
    if agent is not None and agent.llm_config_id:
        provider = await LLMProviderQuerySet().get(db, agent.llm_config_id)
        if provider is not None and provider.graph_id == graph_id:
            return provider
    return await SessionManager()._resolve_provider(db, graph_id=graph_id, llm_provider_id=fallback_id)


async def open_task_thinking(
    db: AsyncSession,
    *,
    graph: Graph,
    task,
    agent: Agent,
    on_behalf_of_user_id: str,
    body: str | None = None,
    parent_thinking_id: str | None = None,
    delegated_by_step_id: str | None = None,
) -> Thinking:
    """Open the one thinking an assignment (or a delegation) opens.

    There is no session and no assistant message here — a Task is not a
    conversation. Everything else is identical to a session ask, which is the
    point: the trace of a task and the trace of a question are the same shape
    (R1, R3).

    A task-triggered thinking starts at **Plan**: the task body already *is* an
    intent, so there is nothing for *Understand* to settle (docs/for-developers/modules/agents/spec.md).
    """
    thought = Thought(
        graph_id=graph.id,
        session_id=None,
        message_id=None,
        author_id=on_behalf_of_user_id,
        author_kind="user",
        work_item_id=task.id,
        kind="nl",
        body=body if body is not None else task.body or task.title,
        params={"acceptance": task.acceptance or None},
    )
    db.add(thought)
    await db.flush()

    triggered = TriggeredBy.delegation.value if parent_thinking_id else TriggeredBy.task.value
    th = Thinking(
        thought_id=thought.id,
        graph_id=graph.id,
        workflow_key=NL_QUERY.key,
        agent_id=agent.id,
        agent_version=agent.version,
        triggered_by=triggered,
        task_id=task.id,
        parent_thinking_id=parent_thinking_id,
        delegated_by_step_id=delegated_by_step_id,
        on_behalf_of_user_id=on_behalf_of_user_id,
    )
    db.add(th)
    await db.flush()
    _queue_opening(db, th, None, opening_for(agent, ask_kind="nl"))
    await emit_event(
        db,
        action=actions.THINKING_OPEN,
        target_kind=actions.TARGET_THINKING,
        target_id=th.id,
        graph_id=graph.id,
        project_id=task.project_id,
        task_id=task.id,
        thinking_id=th.id,
        actor_kind=ActorKind.agent,
        actor_id=agent.id,
        on_behalf_of_user_id=on_behalf_of_user_id,
        details={"actor_name": agent.name, "parent_thinking_id": parent_thinking_id},
        trace_id=current_trace_id(),
    )
    await db.flush()
    return th


async def resume_turn(
    db: AsyncSession,
    *,
    sess: Session,
    thinking: Thinking,
    answer: str,
) -> tuple[SessionMessage, SessionMessage]:
    """Answer a clarification: the same thinking continues from its cursor under a new reply row (UC7)."""
    if thinking.status != ThinkingStatus.awaiting_input.value:
        raise HTTPException(
            status_code=HTTPStatus.CONFLICT,
            detail={"error": "not_awaiting_input", "message": "This thinking isn't waiting for an answer."},
        )
    wf = _workflow(thinking)
    start = int((thinking.cursor or {}).get("step", 0))
    store = SessionMessageQuerySet()
    user_seq = await store.next_seq(db, session_id=sess.id)
    user_msg = SessionMessage(session_id=sess.id, seq=user_seq, role=SessionMessageRole.user, content=answer)
    prev = await db.get(SessionMessage, thinking.assistant_message_id) if thinking.assistant_message_id else None
    assistant_msg = SessionMessage(
        session_id=sess.id,
        seq=user_seq + 1,
        role=SessionMessageRole.assistant,
        content="Generating model…" if wf.key == MODELLER_GENERATE.key else "Running query…",
        status=SessionMessageStatus.running,
        mode="nl",
        timeout_s=prev.timeout_s if prev else None,
        thinking_id=thinking.id,
    )
    await store.add(db, user_msg)
    await store.add(db, assistant_msg)
    thinking.assistant_message_id = assistant_msg.id
    thinking.status = ThinkingStatus.queued.value
    thinking.finished_at = None
    for i in range(start, len(wf.steps)):
        step = wf.steps[i]
        db.add(
            ThinkingStep(
                thinking_id=thinking.id,
                message_id=assistant_msg.id,
                seq=i,
                task_key=step.task_key,
                label=step.label,
                attempt=await _next_attempt(db, thinking.id, i),
                status=StepStatus.queued.value,
            )
        )
    sess.message_count += 2
    sess.last_status = assistant_msg.status
    await db.flush()
    return user_msg, assistant_msg


async def rerun_turn(
    db: AsyncSession,
    *,
    sess: Session,
    graph: Graph,
    message: SessionMessage,
    actor_id: str,
) -> Thinking:
    """Re-run a reply's query in place: a new ``ql-query`` thinking on the same thought, writing the same row."""
    if not message.source_query:
        raise HTTPException(
            status_code=HTTPStatus.CONFLICT,
            detail={"error": "no_source_query", "message": "Message has no query to re-run."},
        )
    thought_id: str | None = None
    if message.thinking_id:
        prev = await ThinkingQuerySet().get(db, message.thinking_id)
        thought_id = prev.thought_id if prev else None
    if thought_id is None:
        # A reply from before the runtime existed — give it a thought so the rerun is on the record.
        thought = Thought(
            graph_id=graph.id,
            session_id=sess.id,
            message_id=None,
            author_id=actor_id,
            kind="ql",
            body=message.source_query,
            params={"language": message.query_language, "timeout_s": message.timeout_s},
        )
        db.add(thought)
        await db.flush()
        thought_id = thought.id
    th = Thinking(thought_id=thought_id, graph_id=graph.id, workflow_key=QL_QUERY.key, assistant_message_id=message.id)
    db.add(th)
    await db.flush()
    # The runtime reads the ask from the user row before the reply; a re-run
    # asks the stored query, so pin it on the thought params the loop reads.
    message.thinking_id = th.id
    message.status = SessionMessageStatus.running
    # Swap this message's contribution to the session's totals back out; the run adds the new counts.
    sess.node_count -= message.node_count or 0
    sess.edge_count -= message.edge_count or 0
    message.node_count = None
    message.edge_count = None
    _queue_steps(db, th, message.id, QL_QUERY)
    if message.seq == sess.message_count:
        sess.last_status = message.status
    await db.flush()
    return th


def _workflow(th: Thinking) -> Workflow:
    return WORKFLOWS[th.workflow_key]


async def awaiting_thinking(db: AsyncSession, *, sess: Session) -> Thinking | None:
    """The session's newest reply's thinking, when it is waiting for an answer."""
    last = (
        await db.execute(
            select(SessionMessage)
            .where(SessionMessage.session_id == sess.id, SessionMessage.role == SessionMessageRole.assistant)
            .order_by(SessionMessage.seq.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if last is None or not last.thinking_id:
        return None
    th = await ThinkingQuerySet().get(db, last.thinking_id)
    if th is not None and th.status == ThinkingStatus.awaiting_input.value:
        return th
    return None


async def get_thinking_or_404(db: AsyncSession, *, thinking_id: str, graph_id: str, user_id: str) -> Thinking:
    th = await ThinkingQuerySet().get(db, thinking_id)
    if th is None or th.graph_id != graph_id:
        raise HTTPException(status_code=HTTPStatus.NOT_FOUND, detail="Thinking not found.")
    thought = await db.get(Thought, th.thought_id)
    sess = await db.get(Session, thought.session_id) if thought and thought.session_id else None
    # Thinkings are as private as the session they belong to.
    if sess is not None and sess.created_by_id != user_id:
        raise HTTPException(status_code=HTTPStatus.NOT_FOUND, detail="Thinking not found.")
    return th


async def list_steps(db: AsyncSession, *, thinking_id: str) -> list[ThinkingStep]:
    return list(
        (
            await db.execute(
                select(ThinkingStep)
                .where(ThinkingStep.thinking_id == thinking_id)
                .order_by(ThinkingStep.seq, ThinkingStep.attempt)
            )
        ).scalars()
    )


async def steps_for_messages(db: AsyncSession, messages: list[SessionMessage]) -> dict[str, list[ThinkingStep]]:
    """Each reply's steps — from its **current** thinking only (a re-run replaces the list)."""
    wanted = {m.id: m.thinking_id for m in messages if m.thinking_id}
    if not wanted:
        return {}
    rows = (
        await db.execute(
            select(ThinkingStep)
            .where(ThinkingStep.message_id.in_(list(wanted)))
            .order_by(ThinkingStep.seq, ThinkingStep.attempt)
        )
    ).scalars()
    out: dict[str, list[ThinkingStep]] = {}
    for r in rows:
        if r.message_id and wanted.get(r.message_id) == r.thinking_id:
            out.setdefault(r.message_id, []).append(r)
    return out


async def cancel_waiting(db: AsyncSession, *, thinking: Thinking) -> None:
    """Cancel a thinking that is parked on a clarification (nothing is running)."""
    thinking.status = ThinkingStatus.cancelled.value
    for row in await list_steps(db, thinking_id=thinking.id):
        if row.status in {StepStatus.queued.value, StepStatus.needs_input.value}:
            row.status = StepStatus.stopped.value
    await db.flush()


async def list_thinkings(
    db: AsyncSession,
    *,
    graph_id: str,
    agent_id: str | None = None,
    task_id: str | None = None,
    candidates: bool = False,
    limit: int = 50,
) -> tuple[list[dict], int]:
    """Thinkings as list rows, newest first (docs/for-developers/modules/agents/spec.md,
    docs/for-developers/modules/work/spec.md J3/J6).

    Two callers, one query. The Agent surface asks *what has this agent run?*;
    the Workflows library asks *which generated plans served and were never
    promoted?* — its **candidates**. Both want the plan and its verdict and
    neither wants the steps, so the steps are not loaded.

    ``candidates=True`` is the narrower of the two and is defined negatively on
    purpose: a candidate is a plan the engine *generated* (never one a template
    produced — that shape is already in the library), that Verify said **served**,
    and that no library entry claims as its origin. Anything looser would offer
    a person a list of plans to promote that are already promoted, or that
    nobody verified.
    """
    stmt = select(Thinking).where(Thinking.graph_id == graph_id)
    if agent_id:
        stmt = stmt.where(Thinking.agent_id == agent_id)
    if task_id:
        stmt = stmt.where(Thinking.task_id == task_id)
    if candidates:
        # `generated` only: a run off a template is the library entry already.
        # And it must *have* a plan — promotion copies that document into the
        # entry, so a run whose plan was never recorded is not promotable, and
        # offering it would hand a person a button that always fails.
        stmt = stmt.where(Thinking.plan_source == "generated", Thinking.plan.isnot(None))
    rows = list((await db.execute(stmt.order_by(Thinking.queued_at.desc()).limit(limit))).scalars())
    if not rows:
        return [], 0

    ids = [r.id for r in rows]

    # Verify's verdict lives on the step, not the thinking — the same single
    # definition of *served* the library's rate is computed from.
    verdicts: dict[str, str] = {}
    steps = list(
        (
            await db.execute(
                select(ThinkingStep.thinking_id, ThinkingStep.task_key, ThinkingStep.output).where(
                    ThinkingStep.thinking_id.in_(ids)
                )
            )
        ).all()
    )
    counts: dict[str, int] = {}
    for thinking_id, task_key, output in steps:
        counts[thinking_id] = counts.get(thinking_id, 0) + 1
        if task_key == "verify_result":
            served = (output or {}).get("served")
            if isinstance(served, str):
                verdicts[thinking_id] = served

    # Where each run has got to: the furthest step by seq, and how many have
    # finished. A board row says "Execute 5/7", which is a *position*, not a
    # percentage — a plan can replan, and a bar that goes backwards is worse
    # than no bar.
    progress: dict[str, dict] = {}
    for thinking_id, seq, label, step_status in (
        await db.execute(
            select(ThinkingStep.thinking_id, ThinkingStep.seq, ThinkingStep.label, ThinkingStep.status).where(
                ThinkingStep.thinking_id.in_(ids)
            )
        )
    ).all():
        entry = progress.setdefault(thinking_id, {"seq": -1, "label": None, "done": 0, "total": 0})
        entry["total"] = max(entry["total"], seq + 1)
        if step_status == StepStatus.succeeded.value:
            entry["done"] += 1
        # The furthest step that is not merely queued is the one to name.
        if step_status != StepStatus.queued.value and seq > entry["seq"]:
            entry["seq"] = seq
            entry["label"] = label

    promoted = {
        row
        for (row,) in (
            await db.execute(
                select(LibraryWorkflow.promoted_from_thinking_id).where(
                    LibraryWorkflow.promoted_from_thinking_id.in_(ids)
                )
            )
        ).all()
        if row
    }

    titles: dict[str, str] = {}
    task_ids = [r.task_id for r in rows if r.task_id]
    if task_ids:
        titles = dict((await db.execute(select(Task.id, Task.title).where(Task.id.in_(task_ids)))).all())

    items = [
        {
            "id": r.id,
            "workflow_key": r.workflow_key,
            "status": r.status,
            "plan_source": r.plan_source,
            "plan_version": r.plan_version,
            "replans": r.replans,
            "agent_id": r.agent_id,
            "task_id": r.task_id,
            "task_title": titles.get(r.task_id or ""),
            "queued_at": r.queued_at,
            "finished_at": r.finished_at,
            "step_count": counts.get(r.id, 0),
            "step_label": (progress.get(r.id) or {}).get("label"),
            "steps_done": (progress.get(r.id) or {}).get("done", 0),
            "steps_total": (progress.get(r.id) or {}).get("total", 0),
            "served": verdicts.get(r.id),
            "promoted": r.id in promoted,
        }
        for r in rows
    ]
    if candidates:
        items = [i for i in items if i["served"] == "yes" and not i["promoted"]]
    return items, len(items)
