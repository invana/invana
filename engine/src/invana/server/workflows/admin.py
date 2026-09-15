"""starlette-admin views for workflows (migration-plan §4.1).

Beside the code they describe, rather than in one 39-class file.
Sensitive columns stay out of ``fields`` so they are neither shown
nor editable.
"""

from __future__ import annotations

from starlette_admin.contrib.sqla import ModelView


class WorkflowView(ModelView):
    label = "Workflows"
    icon = "fa fa-diagram-next"
    fields = [
        "id",
        "graph_id",
        "key",
        "version",
        "description",
        "spec",
        "intents",
        "source",
        "promoted_from_thinking_id",
        "created_at",
    ]
    search_fields = ["key", "description"]
