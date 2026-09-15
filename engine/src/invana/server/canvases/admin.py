"""starlette-admin views for canvases and their history (migration-plan §4.1)."""

from __future__ import annotations

from starlette_admin import StringField
from starlette_admin.contrib.sqla import ModelView


class CanvasView(ModelView):
    # Heavy render blobs (snapshot / positions / view_state / filters / settings)
    # are excluded from the list for readability — they're JSON payloads, not
    # browsable columns.
    fields = [
        "id",
        "session_id",
        "graph_id",
        "created_by_id",
        "title",
        "instructions",
        "source_query",
        "pinned",
        "archived",
        "created_at",
        "updated_at",
    ]
    search_fields = ["title"]


class CanvasStateView(ModelView):
    # Append-only history (docs/for-developers/modules/explore/features/canvases.md). Heavy render blobs (snapshot /
    # positions /
    # banner / styling / settings) are excluded — JSON payloads, not browsable.
    fields = [
        "id",
        "canvas_id",
        "graph_id",
        "created_by_id",
        "message_id",
        StringField("kind", label="Kind"),
        "label",
        "node_count",
        "edge_count",
        "source_query",
        "created_at",
    ]
    search_fields = ["label"]
