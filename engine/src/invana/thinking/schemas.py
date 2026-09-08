"""Pydantic read/request models for thinkings
(docs/for-developers/modules/ask/features/streaming-and-the-workflow.md)."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class ThinkingStepRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    thinking_id: str
    message_id: str | None = None
    seq: int
    task_key: str
    label: str
    attempt: int
    status: str
    started_at: datetime | None = None
    finished_at: datetime | None = None
    detail: str = ""
    input: dict | None = None
    output: dict | None = None
    error: dict | None = None
    tokens_in: int | None = None
    tokens_out: int | None = None


class ThinkingRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    thought_id: str
    graph_id: str
    workflow_key: str
    status: str
    assistant_message_id: str | None = None
    queued_at: datetime | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    error: dict | None = None
    stream_seq: int
    steps: list[ThinkingStepRead] = []


class ThinkingSummary(BaseModel):
    """One run, as a **list** row — the plan and its verdict, without the steps.

    Two surfaces read this and they want the same five facts: an agent's
    *Recent plans* (what has this agent actually run?) and the Workflows
    library's *candidates* (which generated plans served and were never
    promoted?). Returning the step rows here would make either list an order of
    magnitude larger for nothing — the trace is a per-thinking fetch.
    """

    model_config = ConfigDict(from_attributes=True)

    id: str
    workflow_key: str
    status: str
    #: ``template:<key>@<v>`` · ``generated`` · ``envelope`` · ``promoted:<key>``.
    plan_source: str | None = None
    plan_version: int = 0
    replans: int = 0
    agent_id: str | None = None
    task_id: str | None = None
    #: The task's title, so a row reads without a second round-trip.
    task_title: str | None = None
    queued_at: datetime | None = None
    finished_at: datetime | None = None
    step_count: int = 0
    #: The furthest step that is not merely queued — the row's "Execute" in
    #: ``Execute 5/7``. ``None`` before anything has started.
    step_label: str | None = None
    steps_done: int = 0
    steps_total: int = 0
    #: *Verify*'s verdict — ``yes`` · ``partial`` · ``no``. ``None`` means the
    #: run never reached Verify, which is **not** the same as "did not serve".
    served: str | None = None
    #: True once some library entry records this thinking as its origin.
    promoted: bool = False


class ThinkingListResponse(BaseModel):
    items: list[ThinkingSummary]
    total: int


class ResumeThinking(BaseModel):
    """The user's answer to a clarification (docs/for-developers/modules/ask/spec.md pause / resume)."""

    answer: str = Field(..., min_length=1)


class CancelResponse(BaseModel):
    id: str
    status: str
