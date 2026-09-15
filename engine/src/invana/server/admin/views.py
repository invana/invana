"""starlette-admin model views for the graph modeller."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from starlette.requests import Request
from starlette_admin import DropDown, StringField
from starlette_admin.contrib.sqla import Admin, ModelView

from invana.apps.agents.models import Agent
from invana.apps.canvases.models import Canvas, CanvasState
from invana.apps.datasets.models import Dataset, ImportJob
from invana.apps.graphs.models import Graph, GraphConnection, GraphMember
from invana.apps.llm_providers.models import LLMProvider
from invana.apps.modeller.models import (
    ConstraintDefinition,
    EdgeTypeDefinition,
    GraphModel,
    GraphVersion,
    IndexDefinition,
    ModelLink,
    NodeTypeDefinition,
    PropertyKeyDefinition,
    SchemaProjection,
    TypePropertyMapping,
    ValidationRule,
)
from invana.apps.projects.models import Project, ProjectAssignment
from invana.apps.sessions.models import Session, SessionMessage
from invana.apps.skills.models import Skill
from invana.apps.work.models import Task, TaskDependency
from invana.apps.workflows.models import Workflow
from invana.core.auth.models import PersonalAccessToken, RefreshToken, User
from invana.core.events.models import Event
from invana.server.admin.auth import SuperuserAuthProvider
from invana.thinking.models import (
    Emission,
    ProjectionTemplate,
    PromptAnswer,
    Thinking,
    ThinkingStep,
    Thought,
    ThoughtStream,
)

# Custom templates (currently: base.html with theme switcher) live alongside
# this module. starlette-admin's Jinja loader checks templates_dir first and
# falls through to the package defaults for anything we don't override.
_TEMPLATES_DIR = str(Path(__file__).parent / "templates")


class GraphModelView(ModelView):
    fields = [
        "id",
        "graph_id",
        "name",
        "description",
        StringField("validation_mode", label="Validation Mode"),
        StringField("status", label="Status"),
        "yaml_path",
        "created_at",
        "updated_at",
    ]
    search_fields = ["name"]


class GraphVersionView(ModelView):
    fields = [
        "id",
        "model_id",
        "version",
        StringField("status", label="Status"),
        "change_summary",
        "created_at",
        "activated_at",
    ]
    search_fields = ["version"]


class NodeTypeDefinitionView(ModelView):
    fields = ["id", "version_id", "name", "description", "parent_type", "is_abstract"]
    search_fields = ["name"]


class EdgeTypeDefinitionView(ModelView):
    fields = [
        "id",
        "version_id",
        "name",
        "description",
        "source_node_types",
        "target_node_types",
        StringField("multiplicity", label="Multiplicity"),
    ]
    search_fields = ["name"]


class PropertyKeyDefinitionView(ModelView):
    fields = [
        "id",
        "version_id",
        "name",
        "type",
        StringField("value_cardinality", label="Value Cardinality"),
        "description",
    ]
    search_fields = ["name"]


class TypePropertyMappingView(ModelView):
    fields = [
        "id",
        "property_key_id",
        "node_type_id",
        "edge_type_id",
        "default_value",
        "sort_order",
    ]


class ConstraintDefinitionView(ModelView):
    fields = [
        "id",
        "version_id",
        "name",
        StringField("target_kind", label="Target Kind"),
        "target_label",
        StringField("constraint_type", label="Constraint Type"),
        "properties",
    ]
    search_fields = ["name"]


class ValidationRuleView(ModelView):
    fields = [
        "id",
        "property_key_id",
        "type_property_mapping_id",
        StringField("rule_type", label="Rule Type"),
        "params",
    ]


class IndexDefinitionView(ModelView):
    fields = [
        "id",
        "version_id",
        "name",
        StringField("target_kind", label="Target Kind"),
        "target_label",
        "properties",
        StringField("index_type", label="Index Type"),
        "index_options",
    ]
    search_fields = ["name"]


class ModelLinkView(ModelView):
    """Declared anchors and relationship links
    (docs/for-developers/modules/connect-and-model/features/stitch-models.md)."""

    fields = [
        "id",
        "graph_id",
        StringField("kind", label="Kind"),
        "source_version_id",
        "source_type",
        "target_version_id",
        "target_type",
        "source_property",
        "target_property",
        StringField("identity_match", label="Identity Match"),
        "edge_type",
        "dataset_id",
        "description",
        "created_at",
    ]
    search_fields = ["source_type", "target_type", "edge_type"]


class SchemaProjectionView(ModelView):
    fields = [
        "id",
        "version_id",
        "connector_id",
        StringField("status", label="Status"),
        "operations",
        "errors",
        "projected_at",
    ]


# ---------------------------------------------------------------------------
# Auth views (Layer 1)
#
# Sensitive columns (`password_hash`, `token_hash`) are deliberately omitted
# from `fields` so they aren't displayed or editable. User creation goes through
# the CLI (`invana init`) or the superuser-gated register API, not the admin UI.
# ---------------------------------------------------------------------------


class UserView(ModelView):
    label = "Users"
    icon = "fa fa-user"
    fields = [
        "id",
        "email",
        "username",
        "first_name",
        "last_name",
        "preferences",
        "is_superuser",
        "is_active",
        "username_last_changed_at",
        "created_at",
        "updated_at",
    ]
    search_fields = ["email", "username", "first_name", "last_name"]
    sortable_fields = ["email", "username", "created_at", "updated_at"]

    # Users come from `invana init` (root) or the superuser register API — not admin UI.
    def can_create(self, request: Request) -> bool:
        return False


class GraphContainerView(ModelView):
    label = "Graphs"
    icon = "fa fa-project-diagram"
    fields = [
        "id",
        "slug",
        "name",
        "description",
        "instructions",
        StringField("status", label="Status"),
        "connection",
        "created_by_id",
        "created_at",
        "updated_at",
    ]
    search_fields = ["name", "slug"]
    sortable_fields = ["name", "slug", "created_at"]


class GraphMemberView(ModelView):
    label = "Graph members"
    icon = "fa fa-users"
    # Binary membership post-docs/for-developers/modules/identity-and-access/features/membership.md — no role column.
    fields = [
        "graph_id",
        "user_id",
        "created_at",
    ]
    sortable_fields = ["created_at"]


class RefreshTokenView(ModelView):
    label = "Refresh tokens"
    icon = "fa fa-key"
    fields = [
        "id",
        "user_id",
        "expires_at",
        "revoked_at",
        "created_at",
    ]
    sortable_fields = ["created_at", "expires_at", "revoked_at"]

    # Refresh tokens are session state — view + revoke (delete) only.
    def can_create(self, request: Request) -> bool:
        return False

    def can_edit(self, request: Request) -> bool:
        return False


class PersonalAccessTokenView(ModelView):
    label = "Personal access tokens"
    icon = "fa fa-key"
    # `token_hash` is excluded — a hash is still a credential lookup key, and the
    # secret itself was never stored
    # (docs/for-developers/modules/identity-and-access/features/personal-access-tokens.md PT2).
    fields = [
        "id",
        "user_id",
        "name",
        "last_four",
        "expires_at",
        "last_used_at",
        "revoked_at",
        "created_at",
    ]
    search_fields = ["name"]
    sortable_fields = ["created_at", "last_used_at", "expires_at", "revoked_at"]

    # An operator may revoke one, never mint or re-point one — a token belongs to
    # the person whose identity it carries.
    def can_create(self, request: Request) -> bool:
        return False

    def can_edit(self, request: Request) -> bool:
        return False


class GraphConnectionView(ModelView):
    label = "Graph connections"
    icon = "fa fa-plug"
    fields = [
        "id",
        "graph_id",
        "uri",
        "connector_class",
        "database",
        "read_only",
        StringField("status", label="Status"),
        "model_id",
        "last_health_check_at",
        "latency_ms",
        "server_version",
        "server_version_source",
        "compatibility_status",
        "version_acknowledged",
        "created_at",
        "updated_at",
    ]
    search_fields = ["uri"]


class LLMProviderView(ModelView):
    label = "LLM providers"
    icon = "fa fa-sparkles"
    # ``api_key_encrypted`` deliberately excluded from `fields` — ciphertext
    # isn't useful in admin and we don't want it edited by hand.
    fields = [
        "id",
        "graph_id",
        StringField("provider", label="Provider"),
        "model_id",
        "base_url",
        "guardrails",
        "is_default",
        "last_ping_at",
        "last_ping_ok",
        "last_ping_error",
        "created_at",
        "updated_at",
    ]
    search_fields = ["model_id", "base_url"]


class SkillView(ModelView):
    label = "Skills"
    icon = "fa fa-wand-magic-sparkles"
    fields = [
        "id",
        "graph_id",
        "name",
        "description",
        "content",
        "when_to_use",
        "created_at",
        "updated_at",
    ]
    search_fields = ["name", "description"]


class AgentView(ModelView):
    label = "Agents"
    icon = "fa fa-robot"
    fields = [
        "id",
        "graph_id",
        "key",
        "name",
        "description",
        "kind",
        "status",
        "lifetime",
        "instructions",
        "workflow_spec",
        "llm_config_id",
        "skill_ids",
        "budget",
        "policy",
        "parent_agent_id",
        "spawned_in_thinking_id",
        "version",
        "created_by_kind",
        "created_by_id",
        "created_at",
        "updated_at",
    ]
    search_fields = ["name", "key", "description"]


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


class ProjectView(ModelView):
    label = "Projects"
    icon = "fa fa-folder-open"
    fields = [
        "id",
        "graph_id",
        "key",
        "name",
        "description",
        "status",
        "created_by_kind",
        "created_by_id",
        "created_at",
        "updated_at",
    ]
    search_fields = ["key", "name"]


class ProjectAssignmentView(ModelView):
    label = "Project staffing"
    icon = "fa fa-user-plus"
    fields = ["id", "project_id", "principal_kind", "principal_id", "assigned_by_id", "assigned_at"]


class TaskView(ModelView):
    label = "Tasks"
    icon = "fa fa-list-check"
    fields = [
        "id",
        "graph_id",
        "project_id",
        "parent_id",
        "title",
        "body",
        "acceptance",
        "status",
        "assignee_kind",
        "assignee_id",
        "created_by_kind",
        "created_by_id",
        "result",
        "blocked_reason",
        "due_at",
        "closed_at",
        "created_at",
        "updated_at",
    ]
    search_fields = ["title", "body"]


class TaskDependencyView(ModelView):
    label = "Task dependencies"
    icon = "fa fa-arrow-right-long"
    fields = ["id", "task_id", "depends_on_id", "kind", "binds", "created_at"]


class EventView(ModelView):
    """Audit events (docs/for-developers/modules/operate/features/audit-and-activity.md). Read + delete only — admin
    shouldn't be able
    to author new events or rewrite the audit trail in-place."""

    label = "Events"
    icon = "fa fa-clock-rotate-left"
    fields = [
        "id",
        "created_at",
        "graph_id",
        "actor_id",
        StringField("actor_kind", label="Actor kind"),
        "on_behalf_of_user_id",
        "parent_event_id",
        "action",
        "target_kind",
        "target_id",
        "project_id",
        "task_id",
        "thinking_id",
        "thinking_step_id",
        "skill_ids",
        "details",
        "trace_id",
    ]
    search_fields = ["action", "target_id", "target_kind"]
    sortable_fields = ["created_at", "action"]

    def can_create(self, request: Request) -> bool:
        return False

    def can_edit(self, request: Request) -> bool:
        return False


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


class SessionView(ModelView):
    fields = [
        "id",
        "graph_id",
        "created_by_id",
        StringField("surface", label="Surface"),
        "model_id",
        "title",
        "pinned",
        "archived",
        "message_count",
        "node_count",
        "edge_count",
        "last_status",
        "created_at",
        "updated_at",
    ]
    search_fields = ["title"]


class SessionMessageView(ModelView):
    fields = [
        "id",
        "session_id",
        "seq",
        StringField("role", label="Role"),
        StringField("status", label="Status"),
        StringField("operation", label="Operation"),
        StringField("mode", label="Mode"),
        "via",
        "query_language",
        "rationale",
        "clarification_options",
        "feedback",
        "row_count",
        "execution_time_ms",
        "llm_time_ms",
        "timeout_s",
        "thinking_id",
        "created_at",
    ]


# ── Thinkings (docs/for-developers/modules/ask/spec.md ·
# docs/for-developers/modules/ask/features/streaming-and-the-workflow.md) — the run behind a session reply ────────────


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


def mount_admin(app: FastAPI) -> None:
    """Create and mount the starlette-admin instance on *app*.

    Gated by ``SuperuserAuthProvider`` — only users with ``is_superuser=True``
    can sign in. Session cookies via ``SessionMiddleware`` (added in
    ``server/app.py``).
    """
    admin = Admin(
        app.state.sync_engine,
        title="Invana Admin",
        base_url="/admin",
        templates_dir=_TEMPLATES_DIR,
        auth_provider=SuperuserAuthProvider(parent_app=app),
    )
    # ── Identity (Layer 1) ───────────────────────────────────────────────────
    admin.add_view(
        DropDown(
            label="Identity",
            icon="fa fa-id-badge",
            views=[
                UserView(User, label="Users", icon="fa fa-user"),
                RefreshTokenView(RefreshToken, label="Refresh tokens", icon="fa fa-key"),
                PersonalAccessTokenView(PersonalAccessToken, label="Personal access tokens", icon="fa fa-key"),
            ],
        ),
    )

    # ── Graph container + membership (Layer 2 — docs/for-developers/modules/identity-and-access/spec.md)
    # ─────────────────────
    admin.add_view(
        DropDown(
            label="Graphs",
            icon="fa fa-project-diagram",
            views=[
                GraphContainerView(Graph, label="Graphs", icon="fa fa-circle-nodes"),
                GraphConnectionView(GraphConnection, label="Graph connections", icon="fa fa-plug"),
                GraphMemberView(GraphMember, label="Graph members", icon="fa fa-users"),
            ],
        ),
    )

    # ── Graph-scoped bindings (LLM / Skills) ─────────────────────────────────
    admin.add_view(
        DropDown(
            label="Agent bindings",
            icon="fa fa-robot",
            views=[
                LLMProviderView(LLMProvider, label="LLM providers", icon="fa fa-sparkles"),
                SkillView(Skill, label="Skills", icon="fa fa-wand-magic-sparkles"),
            ],
        ),
    )

    # ── Audit (docs/for-developers/modules/operate/features/audit-and-activity.md — domain event log)
    # ───────────────────────────────────
    admin.add_view(
        DropDown(
            label="Audit",
            icon="fa fa-clock-rotate-left",
            views=[
                EventView(Event, label="Events", icon="fa fa-clock-rotate-left"),
            ],
        ),
    )

    # ── Ingestion (datasets + import jobs — docs/for-developers/modules/bring-data-in/features/load-data.md)
    # ─────────────────────────
    admin.add_view(
        DropDown(
            label="Ingestion",
            icon="fa fa-file-import",
            views=[
                DatasetView(Dataset, label="Datasets", icon="fa fa-layer-group"),
                ImportJobView(ImportJob, label="Import jobs", icon="fa fa-file-import"),
            ],
        ),
    )

    # ── Modeller (schema + versions + type / property / constraint defs) ─────
    admin.add_view(
        DropDown(
            label="Modeller",
            icon="fa fa-diagram-project",
            views=[
                GraphModelView(GraphModel, label="Graph models"),
                GraphVersionView(GraphVersion, label="Schema versions"),
                NodeTypeDefinitionView(NodeTypeDefinition, label="Node types"),
                EdgeTypeDefinitionView(EdgeTypeDefinition, label="Edge types"),
                PropertyKeyDefinitionView(PropertyKeyDefinition, label="Property keys"),
                TypePropertyMappingView(TypePropertyMapping, label="Type-property mappings"),
                ConstraintDefinitionView(ConstraintDefinition, label="Constraints"),
                ValidationRuleView(ValidationRule, label="Validation rules"),
                IndexDefinitionView(IndexDefinition, label="Indexes"),
                SchemaProjectionView(SchemaProjection, label="Projections"),
                ModelLinkView(ModelLink, label="Model links"),
            ],
        ),
    )

    # ── Query sessions (docs/for-developers/modules/ask/spec.md) ─────────────────────────────────────────────
    admin.add_view(
        DropDown(
            label="Sessions",
            icon="fa fa-comments",
            views=[
                SessionView(Session, label="Sessions", icon="fa fa-comments"),
                SessionMessageView(SessionMessage, label="Messages", icon="fa fa-message"),
            ],
        ),
    )

    # ── Thinkings (docs/for-developers/modules/ask/spec.md ·
    # docs/for-developers/modules/ask/features/streaming-and-the-workflow.md — the run behind every reply) ───────────
    admin.add_view(
        DropDown(
            label="Thinkings",
            icon="fa fa-brain",
            views=[
                ThoughtView(Thought, label="Thoughts", icon="fa fa-comment"),
                ThinkingView(Thinking, label="Thinkings", icon="fa fa-brain"),
                ThinkingStepView(ThinkingStep, label="Thinking steps", icon="fa fa-list-check"),
                ThoughtStreamView(ThoughtStream, label="Thought stream", icon="fa fa-stream"),
                EmissionView(Emission, label="Emissions", icon="fa fa-square-poll-vertical"),
                ProjectionTemplateView(ProjectionTemplate, label="Projection templates", icon="fa fa-table-cells"),
                PromptAnswerView(PromptAnswer, label="Prompt answers", icon="fa fa-circle-check"),
            ],
        ),
    )

    # ── Agents at work (docs/for-developers/modules/work/spec.md) ─────────────────────────────────────────────
    admin.add_view(
        DropDown(
            label="Agents at work",
            icon="fa fa-robot",
            views=[
                AgentView(Agent, label="Agents", icon="fa fa-robot"),
                WorkflowView(Workflow, label="Workflow library", icon="fa fa-diagram-next"),
                ProjectView(Project, label="Projects", icon="fa fa-folder-open"),
                ProjectAssignmentView(ProjectAssignment, label="Project staffing", icon="fa fa-user-plus"),
                TaskView(Task, label="Tasks", icon="fa fa-list-check"),
                TaskDependencyView(TaskDependency, label="Task dependencies", icon="fa fa-arrow-right-long"),
            ],
        ),
    )

    # ── Explorer canvases (docs/for-developers/modules/explore/features/canvases.md)
    # ──────────────────────────────────────────
    admin.add_view(
        DropDown(
            label="Canvases",
            icon="fa fa-diagram-project",
            views=[
                CanvasView(Canvas, label="Canvases", icon="fa fa-diagram-project"),
                CanvasStateView(CanvasState, label="Canvas versions", icon="fa fa-clock-rotate-left"),
            ],
        ),
    )
    admin.mount_to(app)
