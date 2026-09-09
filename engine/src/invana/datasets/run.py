"""An import run, as a thinking (docs/for-developers/modules/bring-data-in/spec.md BD7).

A load gets a `Thought(kind = "import")` and a `Thinking(workflow_key =
"dataset-import@1")` with four steps written directly:

    validate_records → write_graph → stitch → snapshot_model

They are written rather than planned because there is nothing for a model to
decide about a load (LD6). What this buys is not orchestration — the importer
still runs inline — it is the **trace**: an import shows up in the same step card
an answer does, with the same statuses, timings and details, so Studio grows no
second run UI (BD8).
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING

from invana.thinking.models import StepStatus, Thinking, ThinkingStatus, ThinkingStep, Thought, TriggeredBy

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

WORKFLOW_KEY = "dataset-import@1"

# (task_key, label) in the order the hi-fi draws them.
STEPS: tuple[tuple[str, str], ...] = (
    ("validate_records", "Validate"),
    ("write_graph", "Write"),
    ("stitch", "Stitch"),
    ("snapshot_model", "Snapshot"),
)


def _utcnow() -> datetime:
    return datetime.now(UTC)


class RunTrace:
    """The thinking behind one import, and the four steps it moves through."""

    def __init__(self, thinking: Thinking, steps: dict[str, ThinkingStep]) -> None:
        self.thinking = thinking
        self._steps = steps

    @property
    def thinking_id(self) -> str:
        return self.thinking.id

    def start(self, task_key: str) -> None:
        step = self._steps[task_key]
        step.status = StepStatus.running.value
        step.started_at = _utcnow()

    def finish(self, task_key: str, *, detail: str = "", output: dict | None = None) -> None:
        step = self._steps[task_key]
        step.status = StepStatus.succeeded.value
        step.finished_at = _utcnow()
        step.detail = detail[:255]
        step.output = output

    def fail(self, task_key: str, message: str) -> None:
        step = self._steps[task_key]
        step.status = StepStatus.failed.value
        step.finished_at = _utcnow()
        step.detail = message[:255]
        step.error = {"message": message}

    def running_task(self) -> str | None:
        """Which step was in flight — the one a failure should be attributed to."""
        return next((key for key, step in self._steps.items() if step.status == StepStatus.running.value), None)

    def stop_remaining(self) -> None:
        """A failure stops what never ran — queued steps are not left pretending."""
        for step in self._steps.values():
            if step.status == StepStatus.queued.value:
                step.status = StepStatus.stopped.value

    def succeeded(self) -> None:
        self.thinking.status = ThinkingStatus.succeeded.value
        self.thinking.finished_at = _utcnow()

    def failed(self, message: str) -> None:
        self.thinking.status = ThinkingStatus.failed.value
        self.thinking.finished_at = _utcnow()
        self.thinking.error = {"message": message}


async def open_run_trace(
    session: AsyncSession,
    *,
    graph_id: str,
    dataset_name: str,
    model_name: str,
    source: str,
    actor_id: str | None,
) -> RunTrace:
    """Open the thought and the thinking a load runs as, with its steps queued."""
    thought = Thought(
        graph_id=graph_id,
        author_id=actor_id,
        author_kind="user" if actor_id else "system",
        kind="import",
        body=f"Import {dataset_name}",
        params={"model": model_name, "source": source},
    )
    session.add(thought)
    await session.flush()

    thinking = Thinking(
        thought_id=thought.id,
        graph_id=graph_id,
        workflow_key=WORKFLOW_KEY,
        triggered_by=TriggeredBy.user.value if actor_id else TriggeredBy.schedule.value,
        on_behalf_of_user_id=actor_id,
        status=ThinkingStatus.thinking.value,
        started_at=_utcnow(),
    )
    session.add(thinking)
    await session.flush()

    steps: dict[str, ThinkingStep] = {}
    for seq, (task_key, label) in enumerate(STEPS):
        step = ThinkingStep(
            thinking_id=thinking.id,
            seq=seq,
            task_key=task_key,
            step_id=task_key,
            label=label,
            status=StepStatus.queued.value,
        )
        session.add(step)
        steps[task_key] = step
    await session.flush()
    return RunTrace(thinking, steps)
