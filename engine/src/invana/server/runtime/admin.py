"""starlette-admin views for runtime (migration-plan §4.1).

Beside the code they describe, rather than in one 39-class file.
Sensitive columns stay out of ``fields`` so they are neither shown
nor editable.
"""

from __future__ import annotations

from starlette_admin import StringField
from starlette_admin.contrib.sqla import ModelView


class ThoughtView(ModelView):
    fields = ["id", "graph_id", "session_id", "message_id", "author_id", "kind", "body", "params", "created_at"]
    search_fields = ["body"]


class ThinkingView(ModelView):
    fields = [
        "id",
        "thought_id",
        "graph_id",
        "workflow_key",
        "status",
        "assistant_message_id",
        "queued_at",
        "started_at",
        "finished_at",
        "error",
        "stream_seq",
        "cursor",
    ]


class ThinkingStepView(ModelView):
    fields = [
        "id",
        "thinking_id",
        "message_id",
        "seq",
        "task_key",
        "label",
        "attempt",
        "status",
        "started_at",
        "finished_at",
        "detail",
        "input",
        "output",
        "error",
        "tokens_in",
        "tokens_out",
    ]


class ThoughtStreamView(ModelView):
    fields = ["id", "thinking_id", "seq", "kind", "payload", "idem_key", "created_at"]


class EmissionView(ModelView):
    """One thing a step produced (docs/for-developers/modules/ask/features/the-answer-surface.md)."""

    fields = [
        "id",
        "thinking_id",
        "message_id",
        "step_id",
        "seq",
        StringField("kind", label="Kind"),
        "payload",
        "template_id",
        "citation",
        "created_at",
    ]


class ProjectionTemplateView(ModelView):
    """A declared mapping from a shape to a surface
    (docs/for-developers/modules/ask/features/projections.md)."""

    fields = [
        "id",
        "graph_id",
        "name",
        StringField("kind", label="Kind"),
        StringField("surface", label="Surface"),
        "accepts",
        "spec",
        "intent",
        "version",
        StringField("status", label="Status"),
        "created_at",
    ]
    search_fields = ["name", "intent"]


class PromptAnswerView(ModelView):
    """What a person answered when a step asked."""

    fields = [
        "id",
        "thinking_id",
        "step_seq",
        "template_id",
        StringField("answered_by_kind", label="Answered By Kind"),
        "answered_by_id",
        "value",
        "answered_at",
    ]
