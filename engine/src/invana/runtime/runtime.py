"""The inline runtime — one ``asyncio`` task per thinking (docs/for-developers/modules/ask/spec.md ``inline`` adapter).

``ThinkingRuntime`` owns the interpreter loop of docs/for-developers/modules/ask/features/streaming-and-the-workflow.md:
for each step of
the workflow, mark the row running, run the task, and settle the row as
succeeded / failed / needs_input / stopped — retrying on the classes the step's
policy allows (docs/for-developers/modules/ask/features/when-it-cannot-answer.md), emitting a ``diagnosis`` on a
terminal failure and
writing the assistant reply exactly as the synchronous path used to when the
run ends. It holds **one** DB session for the run (like the request it
replaces) and commits at every step boundary so subscribers replaying from the
record see the same transitions a live tail did.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import random
import time
from datetime import UTC, datetime

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import OperationalError, ProgrammingError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from invana.apps.agents.envelope import Envelope
from invana.apps.agents.models import Agent
from invana.apps.graphs.manager import GraphConnectionManager
from invana.apps.graphs.models import Graph
from invana.apps.llm_providers.store import LLMProviderStore
from invana.apps.sessions.models import Session, SessionMessage, SessionMessageStatus, SessionSurface
from invana.apps.sessions.services import _friendly_query_error, _model_summary, _title_from_text
from invana.apps.sessions.store import SessionStore
from invana.apps.skills.models import Skill
from invana.core.events import actions
from invana.core.events.models import ActorKind, ActorType
from invana.core.events.services import emit_event
from invana.core.telemetry.recorders import add_message_in_flight, record_session_message
from invana.runtime.catalogue import (
    TASKS,
    CannotAnswer,
    NeedsInput,
    RunVars,
    TaskContext,
    TaskFailure,
    assemble_history,
    http_failure,
    load_grounding,
)
from invana.runtime.contention import GraphSlots, Refused
from invana.runtime.delegation import cost_rollup, descendants
from invana.runtime.diagnosis import diagnose, internal_failure
from invana.runtime.models import StepStatus, Thinking, ThinkingStatus, ThinkingStep, Thought
from invana.runtime.planning import plan_payload, queue_plan_steps
from invana.runtime.stream import Emitter, broadcaster
from invana.runtime.workflows import WORKFLOWS, Retry, Step

log = logging.getLogger(__name__)


async def _dispatch(task_key: str, ctx: TaskContext, v: RunVars):
    """Run one task, with connection/config errors landing as failures, not defects.

    Any task that reaches for the graph can raise ``HTTPException`` — a graph
    with no connection, or one that isn't active. Those are facts about the
    graph the reader can act on, so they must arrive as a diagnosis with a
    "Check the connection" route rather than as a crashed run reading
    "something went wrong inside the engine".
    """
    try:
        return await TASKS[task_key](ctx, v)
    except HTTPException as exc:
        raise http_failure(exc) from exc


# Prior turns replayed as NL context (docs/for-developers/modules/ask/spec.md) — same window as the old path.
_HISTORY_TURNS = 6


def _now() -> datetime:
    return datetime.now(UTC)


def _ms(start: datetime | None, end: datetime | None) -> int | None:
    if start is None or end is None:
        return None
    return round((end - start).total_seconds() * 1000)


# **The spec declares, the runtime executes** (docs/for-developers/modules/ask/features/when-it-cannot-answer.md). A
# static
# workflow declares retry on its own step, and that still wins. A *planned*
# step has no static definition, so the fallback is keyed by what the task is —
# which is the same policy expressed one level up.
_TRANSIENT_RETRY = Retry(max_attempts=3, on=frozenset({"transient"}))
_RETRY_BY_TASK: dict[str, Retry] = {"execute_graph_query": _TRANSIENT_RETRY}


def _retry_for(wf, row: ThinkingStep) -> Retry:
    declared = next((s for s in getattr(wf, "steps", ()) if s.task_key == row.task_key), None)
    if declared is not None:
        return declared.retry
    return _RETRY_BY_TASK.get(row.task_key, Retry())


def _awaiting_detail(options: list[str]) -> str:
    """What a paused step says. Not the question — the reply bubble right above
    the step row already carries it verbatim, options and all
    (docs/for-developers/modules/ask/features/streaming-and-the-workflow.md)."""
    n = len(options)
    return f"{n} option{'' if n == 1 else 's'} offered" if n else "waiting on your answer"


def _step_payload(row: ThinkingStep) -> dict:
    return {
        "step_id": row.id,
        "message_id": row.message_id,
        "seq": row.seq,
        "plan_step_id": row.step_id,
        "task_key": row.task_key,
        "skills_offered": list(row.skills_offered or []),
        "skills_applied": list(row.skills_applied or []),
        "child_thinking_id": row.child_thinking_id,
        "label": row.label,
        "attempt": row.attempt,
        "status": row.status,
        "detail": row.detail,
        "started_at": row.started_at,
        "finished_at": row.finished_at,
        "duration_ms": _ms(row.started_at, row.finished_at),
        "input": row.input,
        "output": row.output,
        "error": row.error,
        "tokens_in": row.tokens_in,
        "tokens_out": row.tokens_out,
    }


def message_payload(m: SessionMessage) -> dict:
    """The finalized assistant row, as the stream carries it (mirrors SessionMessageRead)."""
    return {
        "id": m.id,
        "session_id": m.session_id,
        "seq": m.seq,
        "role": m.role.value,
        "content": m.content,
        "status": m.status.value if m.status else None,
        "operation": m.operation,
        "mode": m.mode,
        "via": m.via,
        "query_language": m.query_language,
        "source_query": m.source_query,
        "clarification_options": m.clarification_options,
        "feedback": m.feedback,
        "row_count": m.row_count,
        "execution_time_ms": m.execution_time_ms,
        "llm_time_ms": m.llm_time_ms,
        "timeout_s": m.timeout_s,
        "node_count": m.node_count,
        "edge_count": m.edge_count,
        "thinking_id": m.thinking_id,
        "created_at": m.created_at,
    }


# What a run *ended as*, said the way a reader would say it
# (docs/for-developers/modules/ask/features/when-it-cannot-answer.md CA1). Only
# `cannot_answer` is not derivable from the status, so it is passed explicitly.
_OUTCOME_BY_STATUS = {
    "succeeded": "answered",
    "failed": "failed",
    "cancelled": "cancelled",
}


class ThinkingRuntime:
    """Runs thinkings in-process. Created in the app lifespan; stubbed in route tests."""

    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        manager: GraphConnectionManager,
        encryption_key: str,
    ) -> None:
        self._factory = session_factory
        self._manager = manager
        self._key = encryption_key
        self._tasks: dict[str, asyncio.Task] = {}
        # The Graph's ceiling and its wait queue
        # (docs/for-developers/modules/agents/features/concurrency-and-contention.md).
        # A budget bounds one agent; this bounds the Graph.
        self._slots = GraphSlots()

    # ── lifecycle ─────────────────────────────────────────────────────────────

    async def startup(self) -> None:
        """Fail whatever was mid-flight when the process died — nothing streams forever.

        A database that hasn't had migration 28 applied yet has no ``thinkings``
        table; that must not take the whole API down, so the sweep logs the fix
        (``invana migrate``) and steps aside. The thinking routes will fail until
        the migration runs; everything else boots.
        """
        try:
            async with self._factory() as db:
                stuck = (
                    (
                        await db.execute(
                            select(Thinking).where(
                                Thinking.status.in_([ThinkingStatus.queued.value, ThinkingStatus.thinking.value])
                            )
                        )
                    )
                    .scalars()
                    .all()
                )
                for th in stuck:
                    await self._fail_stale(db, th)
                await db.commit()
        except (ProgrammingError, OperationalError) as exc:
            log.error(
                "thinking: the database is behind the code (%s). Run `invana migrate` — "
                "session asks will fail until the thinking tables exist.",
                type(exc.orig).__name__ if exc.orig else type(exc).__name__,
            )
            return
        if stuck:
            log.warning("thinking: failed %d stale thinking(s) left over from a previous run", len(stuck))

    async def shutdown(self) -> None:
        for task in list(self._tasks.values()):
            task.cancel()
        if self._tasks:
            await asyncio.gather(*self._tasks.values(), return_exceptions=True)

    def submit(self, thinking_id: str) -> None:
        """Start (or resume) a thinking whose rows are already committed.

        Admission against the Graph's ceiling happens inside ``_run`` rather than
        here, because it needs the Graph row and this is a synchronous call from a
        route that has already committed. A run that has to wait does so as a
        **queued** thinking with a position, not as a caller blocked on a lock
        (CC5).
        """
        # The task name is a debugging label, not a module path — literal on
        # purpose, so it survives the package rename (refactor-plan.md §2).
        task = asyncio.create_task(self._run(thinking_id), name=f"invana.thinking.{thinking_id}")
        self._tasks[thinking_id] = task
        task.add_done_callback(lambda t: self._tasks.pop(thinking_id, None))

    def contention(self, graph_id: str) -> dict:
        """What is running in this Graph and what is waiting behind it (CC5, C8)."""
        return self._slots.snapshot(graph_id)

    async def _await_slot(self, db: AsyncSession, th: Thinking, emitter: Emitter) -> bool:
        """Take a slot for *th*, waiting or refusing as the Graph's policy says.

        Returns False when the run was refused — the caller settles it as failed,
        naming the ceiling. A wait polls rather than holding a condition variable:
        the queue is small, the wait is measured in seconds of other people's
        queries, and a poll is the version that cannot deadlock on a task that
        died without releasing.
        """
        graph = await db.get(Graph, th.graph_id)
        ceiling = getattr(graph, "max_concurrent_thinkings", 0) or 0
        policy = getattr(graph, "concurrency_policy", "queue") or "queue"
        if ceiling <= 0:
            return True

        try:
            admission = self._slots.admit(
                graph_id=th.graph_id,
                thinking_id=th.id,
                ceiling=ceiling,
                policy=policy,
                triggered_by=th.triggered_by,
            )
        except Refused as refused:
            await emitter.emit(
                "run.refused_ceiling",
                {"ceiling": refused.ceiling, "running": refused.running, "graph_id": th.graph_id},
            )
            th.status = ThinkingStatus.failed.value
            th.outcome = "failed"
            th.finished_at = _now()
            th.error = {
                "cls": "bound",
                "cause": "graph_ceiling",
                # The bound by name — never "something went wrong" (CC6).
                "message": f"This Graph runs at most {refused.ceiling} thinkings at once, "
                f"and {refused.running} are running. Try again when one finishes.",
            }
            await db.commit()
            return False

        if admission.admitted:
            return True

        # Queued is a state a person can read, with what it is waiting behind.
        await emitter.emit(
            "run.queued",
            {
                "position": admission.position,
                "ceiling": admission.ceiling,
                "running": admission.running,
            },
        )
        while True:
            await asyncio.sleep(0.25)
            if th.id in self._slots.snapshot(th.graph_id)["running"]:
                await emitter.emit("run.started", {"waited": True})
                return True

    async def cancel(self, thinking_id: str) -> bool:
        """Stop a running thinking, and everything it delegated to.

        The cascade walks ``parent_thinking_id`` **down** (docs/for-developers/modules/work/spec.md):
        cancelling a parent while its children keep spending budget would make
        the stop button a lie.
        """
        children: list[str] = []
        async with self._factory() as db:
            with contextlib.suppress(Exception):
                children = await descendants(db, thinking_id)
            # A queued run leaves the line; the others move up on their own
            # (concurrency-and-contention.md — "a queued task cancelled").
            th = await db.get(Thinking, thinking_id)
            if th is not None:
                self._slots.withdraw(graph_id=th.graph_id, thinking_id=thinking_id)
        stopped = False
        for target in [*children, thinking_id]:
            task = self._tasks.get(target)
            if task is None or task.done():
                continue
            task.cancel()
            with contextlib.suppress(BaseException):
                await task
            stopped = True
        return stopped

    # ── the loop ──────────────────────────────────────────────────────────────

    async def _run(self, thinking_id: str) -> None:
        try:
            await self._run_inner(thinking_id)
        except asyncio.CancelledError:
            task = asyncio.current_task()
            if task is not None:
                task.uncancel()
            await self._on_cancelled(thinking_id)
        except Exception as exc:
            log.exception("thinking %s crashed", thinking_id)
            await self._on_crash(thinking_id, exc)
        finally:
            # The slot goes back whatever happened, and the next in line takes it
            # — a run that crashed must not hold the Graph's ceiling down.
            await self._release_slot(thinking_id)
            broadcaster.close(thinking_id)

    async def _release_slot(self, thinking_id: str) -> None:
        """Hand this run's slot to whoever is next in the Graph's queue."""
        async with self._factory() as db:
            th = await db.get(Thinking, thinking_id)
            if th is None:
                return
            self._slots.release(graph_id=th.graph_id, thinking_id=thinking_id)

    async def _run_inner(self, thinking_id: str) -> None:
        emitter = Emitter(self._factory, thinking_id)
        started = time.perf_counter()
        async with self._factory() as db:
            th = await db.get(Thinking, thinking_id)
            if th is None or th.status not in {ThinkingStatus.queued.value, ThinkingStatus.thinking.value}:
                return
            # The Graph's ceiling, before anything else runs: a slot, a place in
            # the queue with a position, or a refusal naming the bound
            # (docs/for-developers/modules/agents/features/concurrency-and-contention.md).
            if not await self._await_slot(db, th, emitter):
                return
            thought = await db.get(Thought, th.thought_id)
            graph = await db.get(Graph, th.graph_id)
            assert thought and graph
            # A task-triggered or delegated thinking has no session and no
            # reply row. Everything below tolerates both being None, which is
            # what makes "a task is worked through as thoughts" true rather
            # than aspirational.
            sess = await db.get(Session, thought.session_id) if thought.session_id else None
            assistant = await db.get(SessionMessage, th.assistant_message_id) if th.assistant_message_id else None
            user_msg = None
            if sess is not None and assistant is not None:
                user_msg = (
                    await db.execute(
                        select(SessionMessage).where(
                            SessionMessage.session_id == sess.id, SessionMessage.seq == assistant.seq - 1
                        )
                    )
                ).scalar_one_or_none()

            wf = WORKFLOWS[th.workflow_key]
            # A cursor exists only after a pause for input, so it is also how a
            # run knows it is *resuming*: this pass answers `question`, and
            # `prompt` below is the answer the user gave.
            cursor = th.cursor or {}
            start_index = int(cursor.get("step", 0))
            answering = cursor.get("question")
            params = thought.params or {}
            mode = thought.kind
            surface = (
                (sess.surface.value if isinstance(sess.surface, SessionSurface) else str(sess.surface))
                if sess is not None
                else "task"
            )

            agent = await db.get(Agent, th.agent_id) if th.agent_id else None
            provider = await self._provider_for(db, agent=agent, params=params)
            skills = await self._skills_for(db, agent=agent, graph_id=graph.id)
            history = (
                assemble_history(
                    await SessionStore().list_recent_messages(
                        db, session_id=sess.id, before_seq=user_msg.seq, limit=_HISTORY_TURNS * 2
                    )
                )
                if sess is not None and user_msg is not None
                else []
            )
            v = RunVars(
                graph=graph,
                sess=sess,
                actor_id=thought.author_id or "",
                encryption_key=self._key,
                user_message_id=user_msg.id if user_msg else "",
                user_seq=user_msg.seq if user_msg else 0,
                assistant_message_id=assistant.id if assistant else "",
                mode=mode,
                prompt=(user_msg.content if user_msg else thought.body),
                answering=answering,
                language=params.get("language"),
                timeout_s=params.get("timeout_s"),
                parameters=params.get("parameters"),
                provider=provider,
                history=history,
                grounding=await load_grounding(db, graph.id) if wf.key != "modeller-generate" else None,
                skills=skills,
                instructions=graph.instructions or "",
                agent=agent,
                envelope=Envelope.from_spec(agent.workflow_spec, budget=agent.effective_budget) if agent else None,
                thinking=th,
            )

            th.status = ThinkingStatus.thinking.value
            th.started_at = _now()
            th.cursor = None
            await db.commit()
            add_message_in_flight(1, mode=mode, surface=surface)
            await emitter.emit(
                "thinking.started",
                {
                    "thinking_id": th.id,
                    "message_id": assistant.id if assistant else None,
                    "workflow": wf.key,
                    "agent_id": th.agent_id,
                    "agent": agent.name if agent else None,
                    "task_id": th.task_id,
                    "started_at": th.started_at,
                },
            )

            status_label = "error"
            try:
                outcome = await self._loop(db, emitter, th, wf, v, assistant, start_index)
                status_label = outcome
            finally:
                record_session_message(
                    mode=mode,
                    surface=surface,
                    duration_ms=(time.perf_counter() - started) * 1000,
                    status=status_label,
                )
                add_message_in_flight(-1, mode=mode, surface=surface)

    async def _provider_for(self, db: AsyncSession, *, agent: Agent | None, params: dict):
        """The agent's provider, with the thought's own as the pre-agent fallback."""
        if agent is not None and agent.llm_config_id:
            provider = await LLMProviderStore().get(db, agent.llm_config_id)
            if provider is not None:
                return provider
        if params.get("llm_provider_id"):
            return await LLMProviderStore().get(db, params["llm_provider_id"])
        return None

    async def _skills_for(self, db: AsyncSession, *, agent: Agent | None, graph_id: str) -> list[Skill]:
        """The prose this run's prompts carry.

        An agent with no explicit binding gets every skill in the graph — the
        behaviour before agents existed, and what the seeded Explorer wants
        (docs/for-developers/modules/work/spec.md). An authored agent's empty list means *no skills*, and
        is distinguishable because seeded agents ship with none set.
        """
        stmt = select(Skill).where(Skill.graph_id == graph_id)
        if agent is not None and agent.skill_ids:
            stmt = stmt.where(Skill.id.in_(list(agent.skill_ids)))
        return list((await db.execute(stmt.order_by(Skill.name))).scalars().all())

    async def _loop(
        self,
        db: AsyncSession,
        emitter: Emitter,
        th: Thinking,
        wf,
        v: RunVars,
        assistant: SessionMessage | None,
        start_index: int,
    ) -> str:
        """Returns the metric status label: ok · clarify · cannot_answer · error.

        The list of steps is read from ``thinking_steps`` each pass rather than
        from a static workflow, because a *Plan* step appends to it mid-run.
        That is the whole difference between a planned workflow and a fixed
        one — the loop cannot know its own length when it starts.
        """
        message_id = assistant.id if assistant else None
        i = start_index
        while True:
            queued = await self._pending_rows(db, th, message_id)
            if i >= len(queued):
                break
            row = queued[i]
            step = Step(task_key=row.task_key, label=row.label, retry=_retry_for(wf, row))
            attempt = row.attempt
            while True:
                row.status = StepStatus.running.value
                row.started_at = _now()
                await db.commit()
                await emitter.emit("step.started", _step_payload(row))
                ctx = TaskContext(db=db, manager=self._manager, emitter=emitter, step=row, runtime=self)
                try:
                    out = await _dispatch(step.task_key, ctx, v)
                except CannotAnswer as cannot:
                    # A legitimate outcome: the thinking **succeeds**, and the
                    # remaining planned rows are dropped rather than left
                    # queued forever (promise #4).
                    row.status = StepStatus.succeeded.value
                    row.finished_at = _now()
                    row.detail = "cannot answer · outside this graph"
                    row.output = {"cannot_answer": cannot.reason}
                    await self._drop_pending(db, th, message_id)
                    await db.commit()
                    await emitter.emit("step.finished", _step_payload(row))
                    await self._finish_cannot_answer(db, emitter, th, v, assistant, cannot.reason)
                    return "cannot_answer"
                except NeedsInput as ni:
                    # Rounds are bounded (docs/for-developers/modules/agents/spec.md): past `max_clarifications`
                    # the step must decide rather than ask again. Never a
                    # silent loop, and never an unattended thinking asking a
                    # question nobody is there to answer.
                    limit = v.envelope.max_clarifications if v.envelope else 3
                    unattended = assistant is None or (
                        v.agent is not None and v.agent.effective_policy.get("unattended", False)
                    )
                    if unattended or th.clarifications >= limit:
                        reason = (
                            f"I still need to know: {ni.question}"
                            if unattended
                            else f"I asked {th.clarifications} time(s) and still cannot settle: {ni.question}"
                        )
                        row.status = StepStatus.succeeded.value
                        row.finished_at = _now()
                        row.detail = "cannot answer · unanswered question"
                        row.output = {"cannot_answer": reason, "question": ni.question}
                        await self._drop_pending(db, th, message_id)
                        await db.commit()
                        await emitter.emit("step.finished", _step_payload(row))
                        await emitter.emit("cannot_answer", {"reason": reason, "stage": step.task_key})
                        await self._finish_cannot_answer(db, emitter, th, v, assistant, reason)
                        await self._mark_task_needs_input(db, th, ni.question)
                        return "cannot_answer"
                    th.clarifications += 1
                    row.status = StepStatus.needs_input.value
                    row.finished_at = _now()
                    row.detail = f"needs input · {_awaiting_detail(ni.options)}"
                    th.status = ThinkingStatus.awaiting_input.value
                    # The cursor carries the question, not just where to resume:
                    # the attempt that continues the run records what it was
                    # answering, so each round of a multi-question clarification
                    # is auditable from its own step
                    # (docs/for-developers/modules/ask/features/streaming-and-the-workflow.md).
                    th.cursor = {"step": i, "question": ni.question}
                    await self._finish_needs_input(db, v, assistant, ni)
                    await db.commit()
                    await emitter.emit("step.needs_input", _step_payload(row))
                    await emitter.emit(
                        "clarification.requested",
                        {
                            "question": ni.question,
                            "options": ni.options,
                            "round": th.clarifications,
                            "message": message_payload(assistant) if assistant else None,
                        },
                    )
                    return "clarify"
                except TaskFailure as failure:
                    row.status = StepStatus.failed.value
                    row.finished_at = _now()
                    row.detail = f"failed · {failure.short}"[:255]
                    row.error = {"cls": failure.cls, "cause": failure.cause, "message": failure.message}
                    if failure.raw:
                        row.error["raw"] = failure.raw[:2000]
                    will_retry = failure.cls in step.retry.on and attempt < step.retry.max_attempts
                    await db.commit()
                    await emitter.emit("step.finished", _step_payload(row))
                    if will_retry:
                        attempt += 1
                        delay_ms = step.retry.delay_ms(attempt - 1, random.random())
                        row = ThinkingStep(
                            thinking_id=th.id,
                            message_id=message_id,
                            seq=row.seq,
                            step_id=row.step_id,
                            task_key=step.task_key,
                            label=step.label,
                            args=row.args,
                            attempt=attempt,
                            status=StepStatus.queued.value,
                            detail=f"retrying {attempt}/{step.retry.max_attempts} · {failure.short}"[:255],
                        )
                        db.add(row)
                        await db.commit()
                        await emitter.emit(
                            "step.retrying",
                            {**_step_payload(row), "reason": failure.short, "delay_ms": round(delay_ms)},
                        )
                        await asyncio.sleep(delay_ms / 1000)
                        continue
                    await self._finish_failed(db, emitter, th, v, assistant, failure, attempts=attempt)
                    return "error"
                # settled
                row.status = StepStatus.succeeded.value
                row.finished_at = _now()
                row.detail = out.detail[:255]
                row.input = out.input or row.input
                row.output = out.output or row.output
                row.tokens_in = out.tokens_in if out.tokens_in is not None else row.tokens_in
                row.tokens_out = out.tokens_out if out.tokens_out is not None else row.tokens_out
                await db.commit()
                await emitter.emit("step.finished", _step_payload(row))
                # A Plan step appends the rest of the run. The rows are written
                # and emitted **before** any of them starts, which is the
                # "this is what I'm about to do" moment plan-first buys.
                if ctx.planned:
                    await self._land_plan(db, emitter, th, v, message_id, ctx.planned, after=row.seq)
                    v.plan_steps = list(ctx.planned)
                break
            i += 1
        await self._finish_ok(db, emitter, th, v, assistant)
        return "ok"

    # ── the plan ──────────────────────────────────────────────────────────────

    async def _land_plan(
        self,
        db: AsyncSession,
        emitter: Emitter,
        th: Thinking,
        v: RunVars,
        message_id: str | None,
        steps: list,
        *,
        after: int,
    ) -> None:
        th.plan_version += 1
        payload = plan_payload(steps, source=v.plan_source or "generated", version=th.plan_version)
        th.plan = payload
        th.plan_source = v.plan_source
        await queue_plan_steps(db, thinking=th, message_id=message_id, steps=steps, start_seq=after + 1)
        await db.commit()
        await emitter.emit("plan.proposed" if th.plan_version == 1 else "plan.revised", payload)

    async def _pending_rows(self, db: AsyncSession, th: Thinking, message_id: str | None) -> list[ThinkingStep]:
        """The run's steps in order, newest attempt per position.

        Re-read each pass because *Plan* appends to this list mid-run.
        """
        stmt = select(ThinkingStep).where(ThinkingStep.thinking_id == th.id)
        if message_id is not None:
            stmt = stmt.where(ThinkingStep.message_id == message_id)
        rows = list((await db.execute(stmt.order_by(ThinkingStep.seq, ThinkingStep.attempt))).scalars().all())
        latest: dict[int, ThinkingStep] = {}
        for row in rows:
            latest[row.seq] = row
        return [latest[seq] for seq in sorted(latest)]

    async def _drop_pending(self, db: AsyncSession, th: Thinking, message_id: str | None) -> None:
        """Remove the rows a run will never reach.

        Used when *Understand* says the ask is outside the graph: leaving
        Translate · Validate · Execute queued forever would read as a run that
        stalled, when in fact it finished with an answer.
        """
        for row in await self._pending_rows(db, th, message_id):
            if row.status == StepStatus.queued.value:
                await db.delete(row)

    # ── settling the reply ────────────────────────────────────────────────────

    async def _finish_ok(
        self, db: AsyncSession, emitter: Emitter, th: Thinking, v: RunVars, m: SessionMessage | None
    ) -> None:
        if m is None:
            await self._settle(db, emitter, th, v, None, ThinkingStatus.succeeded)
            return
        sess = v.sess
        m.status = SessionMessageStatus.ok
        m.timeout_s = v.timeout_s
        if th.workflow_key == "modeller-generate":
            assert v.proposal is not None and v.counts is not None
            m.via = v.via
            m.llm_time_ms = round(v.llm_ms) if v.llm_ms is not None else None
            m.content = _model_summary(v.proposal.summary, v.counts)
        else:
            r = v.result
            assert r is not None
            m.source_query = v.query
            m.query_language = r.query_language
            m.via = v.via or {"cypher": "Cypher", "gremlin": "Gremlin"}.get(r.query_language, r.query_language)
            m.rationale = v.rationale
            m.llm_time_ms = round(v.llm_ms) if v.llm_ms is not None else None
            m.row_count = r.row_count
            m.execution_time_ms = r.execution_time_ms
            m.node_count = v.nodes
            m.edge_count = v.edges
            m.content = v.summary or ""
            if sess is not None:
                sess.node_count += v.nodes
                sess.edge_count += v.edges
        await self._settle(db, emitter, th, v, m, ThinkingStatus.succeeded)

    async def _finish_cannot_answer(
        self,
        db: AsyncSession,
        emitter: Emitter,
        th: Thinking,
        v: RunVars,
        m: SessionMessage | None,
        reason: str,
    ) -> None:
        """*Cannot answer* is an outcome, not a failure — the thinking succeeds.

        Studio styles it as deliberately not-an-answer (promise #4); making it
        a failure here would put it next to "the graph timed out", which is a
        different thing entirely.
        """
        if m is not None:
            m.status = SessionMessageStatus.ok
            m.content = reason
            m.via = v.via
            m.llm_time_ms = round(v.llm_ms) if v.llm_ms is not None else None
            m.timeout_s = v.timeout_s
        v.summary = reason
        await self._settle(db, emitter, th, v, m, ThinkingStatus.succeeded, outcome="cannot_answer")

    async def _finish_needs_input(self, db: AsyncSession, v: RunVars, m: SessionMessage | None, ni: NeedsInput) -> None:
        if m is None or v.sess is None:
            return
        m.status = SessionMessageStatus.ok
        m.content = ni.question
        # An empty list is not "no clarification" — it is a question the model
        # asked with nothing to pick from (a country, a name, a number), which
        # the user answers by typing. Collapsing it to NULL, as this once did,
        # left the reply indistinguishable from an ordinary answer on the
        # record: Studio then printed the question as a plain sentence with no
        # way to respond, under a run still saying "waiting on your answer".
        m.clarification_options = list(ni.options)
        m.via = v.via
        m.llm_time_ms = round(v.llm_ms) if v.llm_ms is not None else None
        m.timeout_s = v.timeout_s
        v.sess.last_status = m.status
        if not v.sess.title:
            v.sess.title = _title_from_text(v.prompt)

    async def _finish_failed(
        self,
        db: AsyncSession,
        emitter: Emitter,
        th: Thinking,
        v: RunVars,
        m: SessionMessage | None,
        failure: TaskFailure,
        *,
        attempts: int,
    ) -> None:
        th.error = {"cls": failure.cls, "cause": failure.cause, "message": failure.message}
        if m is None:
            await emitter.emit("diagnosis", diagnose(failure, mode=v.mode, attempts=attempts))
            await self._settle(db, emitter, th, v, None, ThinkingStatus.failed)
            return
        m.status = SessionMessageStatus.error
        m.source_query = v.query if v.query and th.workflow_key != "modeller-generate" else m.source_query
        m.via = v.via or m.via
        m.rationale = v.rationale or m.rationale
        m.llm_time_ms = round(v.llm_ms) if v.llm_ms is not None else m.llm_time_ms
        m.timeout_s = v.timeout_s
        if failure.cause in {"timeout", "query_invalid", "db_error"} and v.mode == "nl":
            category = {"timeout": "timeout", "query_invalid": "syntax"}.get(failure.cause, "unknown")
            m.content = _friendly_query_error(category)
        else:
            m.content = failure.message
        th.error = {"cls": failure.cls, "cause": failure.cause, "message": failure.message}
        await emitter.emit("diagnosis", diagnose(failure, mode=v.mode, attempts=attempts))
        await self._settle(db, emitter, th, v, m, ThinkingStatus.failed)

    async def _settle(
        self,
        db: AsyncSession,
        emitter: Emitter,
        th: Thinking,
        v: RunVars,
        m: SessionMessage | None,
        status: ThinkingStatus,
        outcome: str | None = None,
    ) -> None:
        sess = v.sess
        if sess is not None and m is not None:
            sess.last_status = m.status
            if not sess.title:
                sess.title = _title_from_text(v.prompt)
        th.status = status.value
        # How a reader would say it ended
        # (docs/for-developers/modules/ask/features/when-it-cannot-answer.md CA1). Distinct
        # from ``status``: a run that finished cleanly having found nothing is
        # *succeeded* and *cannot_answer*, and those are not the same claim.
        th.outcome = outcome or _OUTCOME_BY_STATUS.get(status.value)
        th.finished_at = _now()
        rollup = await cost_rollup(db, thinking_id=th.id)
        agent_kwargs: dict = {"actor_type": ActorType.system, "actor_id": None}
        if th.agent_id and th.on_behalf_of_user_id:
            # An agent's own row names the human it acted for; a session reply
            # settled by the engine stays `system`, as it was.
            agent_kwargs = {
                "actor_kind": ActorKind.agent,
                "actor_id": th.agent_id,
                "on_behalf_of_user_id": th.on_behalf_of_user_id,
            }
        await emit_event(
            db,
            action=actions.THINKING_FINISH,
            target_kind=actions.TARGET_SESSION if sess is not None else actions.TARGET_THINKING,
            target_id=sess.id if sess is not None else th.id,
            graph_id=v.graph.id,
            task_id=th.task_id,
            thinking_id=th.id,
            details={
                "thinking_id": th.id,
                "workflow": th.workflow_key,
                "status": status.value,
                "outcome": th.outcome,
                "duration_ms": _ms(th.started_at, th.finished_at),
                "verdict": v.verdict,
                **rollup,
            },
            **agent_kwargs,
        )
        await db.commit()
        if th.task_id and status is ThinkingStatus.succeeded and th.parent_thinking_id is None:
            await self._settle_task(db, th, v)
        await emitter.emit(
            "thinking.done",
            {
                "thinking_id": th.id,
                "status": status.value,
                "outcome": th.outcome,
                "verdict": v.verdict,
                "cost": rollup,
                "message": message_payload(m) if m else None,
            },
        )

    async def _mark_task_needs_input(self, db: AsyncSession, th: Thinking, question: str) -> None:
        """An unattended agent's unanswered question moves the task, not the run.

        The thinking is finished — it said what it could not settle. The task
        goes ``needs_input`` so *the assignee's human* sees the question and
        can answer it, which is the only place an answer can come from
        (docs/for-developers/modules/work/spec.md, unattended).
        """
        if not th.task_id:
            return
        from invana.apps.work.models import Task, TaskStatus

        task = await db.get(Task, th.task_id)
        if task is None or not task.is_open:
            return
        task.status = TaskStatus.needs_input.value
        task.blocked_reason = question[:255]
        await emit_event(
            db,
            action=actions.TASK_NEEDS_INPUT,
            target_kind=actions.TARGET_TASK,
            target_id=task.id,
            graph_id=th.graph_id,
            project_id=task.project_id,
            task_id=task.id,
            thinking_id=th.id,
            actor_kind=ActorKind.agent if th.agent_id else ActorKind.system,
            actor_id=th.agent_id,
            on_behalf_of_user_id=th.on_behalf_of_user_id,
            details={"question": question[:500]},
        )
        await db.commit()

    async def _settle_task(self, db: AsyncSession, th: Thinking, v: RunVars) -> None:
        """A finished task thinking posts a **result**, never `done`.

        This is the governance seam: the agent states what it found, a human
        accepts. Nothing here can move the task past ``review``.
        """
        from invana.apps.work.models import Task
        from invana.apps.work.schemas import TaskResultRequest
        from invana.apps.work.services import post_result

        task = await db.get(Task, th.task_id)
        if task is None or not task.is_open:
            return
        emitted = [
            {"thinking_id": th.id, "kind": kind}
            for kind in (["graph"] if v.nodes or v.edges else ["table"] if v.result else [])
        ]
        await post_result(
            db,
            graph=v.graph,
            task=task,
            payload=TaskResultRequest(
                summary=v.summary or "",
                thinking_ids=[th.id],
                emitted=emitted,
            ),
            actor_kind=ActorKind.agent,
            actor_id=th.agent_id,
            actor_name=v.agent.name if v.agent else None,
            on_behalf_of_user_id=th.on_behalf_of_user_id,
            thinking_id=th.id,
        )
        await db.commit()

    # ── abnormal endings ──────────────────────────────────────────────────────

    async def _on_cancelled(self, thinking_id: str) -> None:
        emitter = Emitter(self._factory, thinking_id)
        async with self._factory() as db:
            th = await db.get(Thinking, thinking_id)
            if th is None:
                return
            m = await db.get(SessionMessage, th.assistant_message_id) if th.assistant_message_id else None
            # Only the step that was running is "stopped"; the ones after it stay
            # queued so the list shows how far the run got (UC9).
            for row in await self._open_rows(db, th):
                if row.status == StepStatus.running.value:
                    row.status = StepStatus.stopped.value
                    row.finished_at = _now()
                    row.detail = "stopped"
            th.status = ThinkingStatus.cancelled.value
            th.outcome = "cancelled"
            th.finished_at = _now()
            if m is not None:
                m.status = SessionMessageStatus.stopped
                m.content = "Stopped by you."
                sess = await db.get(Session, m.session_id)
                if sess is not None:
                    sess.last_status = m.status
            await emit_event(
                db,
                action=actions.THINKING_CANCEL,
                target_kind=actions.TARGET_SESSION,
                target_id=m.session_id if m else None,
                graph_id=th.graph_id,
                actor_id=None,
                actor_type=ActorType.system,
                details={"thinking_id": th.id},
            )
            await db.commit()
            await emitter.emit(
                "thinking.cancelled",
                {"thinking_id": th.id, "status": th.status, "message": message_payload(m) if m else None},
            )

    async def _on_crash(self, thinking_id: str, exc: BaseException) -> None:
        emitter = Emitter(self._factory, thinking_id)
        failure = internal_failure(exc)
        async with self._factory() as db:
            th = await db.get(Thinking, thinking_id)
            if th is None:
                return
            for row in await self._open_rows(db, th):
                row.status = StepStatus.failed.value
                row.finished_at = _now()
                row.detail = "failed · engine error"
                row.error = {"cls": "defect", "cause": "internal", "message": failure.message}
            th.status = ThinkingStatus.failed.value
            th.outcome = "failed"
            th.finished_at = _now()
            th.error = {"cls": "defect", "cause": "internal", "message": failure.message, "raw": repr(exc)[:2000]}
            m = await db.get(SessionMessage, th.assistant_message_id) if th.assistant_message_id else None
            if m is not None:
                m.status = SessionMessageStatus.error
                m.content = failure.message
                sess = await db.get(Session, m.session_id)
                if sess is not None:
                    sess.last_status = m.status
            await db.commit()
            with contextlib.suppress(Exception):
                await emitter.emit("diagnosis", diagnose(failure, mode="nl", attempts=1))
                await emitter.emit(
                    "thinking.done",
                    {"thinking_id": th.id, "status": th.status, "message": message_payload(m) if m else None},
                )

    async def _fail_stale(self, db: AsyncSession, th: Thinking) -> None:
        for row in await self._open_rows(db, th):
            row.status = StepStatus.failed.value
            row.finished_at = _now()
            row.detail = "failed · the engine restarted while this was running"
            row.error = {"cls": "defect", "cause": "internal", "message": "engine restarted"}
        th.status = ThinkingStatus.failed.value
        th.outcome = "failed"
        th.finished_at = _now()
        th.error = {"cls": "defect", "cause": "internal", "message": "The engine restarted while this was running."}
        if th.assistant_message_id:
            m = await db.get(SessionMessage, th.assistant_message_id)
            if m is not None and m.status == SessionMessageStatus.running:
                m.status = SessionMessageStatus.error
                m.content = "The engine restarted while this was running."
                sess = await db.get(Session, m.session_id)
                if sess is not None:
                    sess.last_status = m.status

    async def _open_rows(self, db: AsyncSession, th: Thinking) -> list[ThinkingStep]:
        return list(
            (
                await db.execute(
                    select(ThinkingStep).where(
                        ThinkingStep.thinking_id == th.id,
                        ThinkingStep.status.in_([StepStatus.queued.value, StepStatus.running.value]),
                    )
                )
            ).scalars()
        )
