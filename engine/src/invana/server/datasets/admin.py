"""starlette-admin views for datasets (migration-plan §4.1).

Beside the code they describe, rather than in one 39-class file.
Sensitive columns stay out of ``fields`` so they are neither shown
nor editable.
"""

from __future__ import annotations

from starlette.requests import Request
from starlette_admin import StringField
from starlette_admin.contrib.sqla import ModelView


class DatasetView(ModelView):
    label = "Datasets"
    icon = "fa fa-layer-group"
    fields = [
        "id",
        "graph_id",
        "model_id",
        "name",
        "description",
        "storage_uri",
        "record_counts",
        "last_job_id",
        "created_at",
        "updated_at",
    ]
    search_fields = ["name"]


class ImportJobView(ModelView):
    label = "Import jobs"
    icon = "fa fa-file-import"
    fields = [
        "id",
        "dataset_id",
        StringField("status", label="Status"),
        "model_version_id",
        "records_total",
        "records_processed",
        "error_count",
        "warning_count",
        "report",
        "logs",
        "actor_id",
        "actor_label",
        "invocation",
        "started_at",
        "finished_at",
        "created_at",
    ]
    sortable_fields = ["created_at", "finished_at"]

    # Jobs are produced by imports — admin is read + delete only.
    def can_create(self, request: Request) -> bool:
        return False

    def can_edit(self, request: Request) -> bool:
        return False
