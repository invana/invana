"""Action vocabulary for audit events (docs/for-developers/modules/operate/features/audit-and-activity.md § Action
vocabulary).

Hierarchical dotted-path strings keyed by feature area. Callers should
reference these constants rather than passing strings so the vocabulary stays
greppable and a renamed action surfaces as a compile-time miss.

New actions go here as services land. Keep the prefix consistent with the
feature area so `?action_prefix=skill.` continues to work in the read API.
"""

from __future__ import annotations

# ── Graph container (docs/for-developers/modules/identity-and-access/spec.md)
# ─────────────────────────────────────────────────
GRAPH_CREATE = "graph.create"
GRAPH_UPDATE = "graph.update"
GRAPH_DELETE = "graph.delete"
GRAPH_ARCHIVE = "graph.archive"
GRAPH_UNARCHIVE = "graph.unarchive"

# ── GraphConnection ───────────────────────────────────────────────────────────
CONNECTION_ATTACH = "connection.attach"
CONNECTION_UPDATE = "connection.update"
CONNECTION_DELETE = "connection.delete"
CONNECTION_TEST = "connection.test"
CONNECTION_PING = "connection.ping"
CONNECTION_INTROSPECT = "connection.introspect"
# Backend version compatibility (docs/for-developers/modules/graph-connectors/features/capabilities.md)
CONNECTION_VERSION_DETECTED = "connection.version_detected"
CONNECTION_COMPATIBILITY_DOWNGRADE = "connection.compatibility_downgrade"
CONNECTION_VERSION_ACKNOWLEDGE = "connection.version_acknowledge"
CONNECTION_VERSION_DECLARE = "connection.version_declare"

# ── Members ───────────────────────────────────────────────────────────────────
# Membership is binary post-docs/for-developers/modules/identity-and-access/features/membership.md; the owner is added
# once at graph creation.
# Role-change / removal / invitation actions were removed with the feature.
MEMBER_ADD = "member.add"

# ── LLM providers (docs/for-developers/modules/operate/features/audit-and-activity.md)
# ─────────────────────────────────────────────
LLM_CREATE = "llm.create"
LLM_UPDATE = "llm.update"
LLM_DELETE = "llm.delete"
LLM_PING = "llm.ping"
LLM_SET_DEFAULT = "llm.set_default"
# NL → query mapping (docs/for-developers/modules/ask/features/ask-in-natural-language.md); target = session
LLM_TRANSLATE = "llm.translate"

# ── Skills ────────────────────────────────────────────────────────────────────
SKILL_CREATE = "skill.create"
SKILL_UPDATE = "skill.update"
SKILL_DELETE = "skill.delete"
# The model reported following the skill on a step (docs/for-developers/modules/work/spec.md — a
# self-report, labelled as one; ``skill.invoke`` needs executable skills).
SKILL_APPLY = "skill.apply"

# ── Graph models (modeller; docs/for-developers/modules/connect-and-model/features/domain-models.md)
# ──────────────────────────────────────────
MODEL_CREATE = "model.create"
MODEL_UPDATE = "model.update"
MODEL_DELETE = "model.delete"
MODEL_ACTIVATE = "model.activate"
# NL → proposed model written to a draft (docs/for-developers/modules/ask/spec.md); target = session
MODEL_GENERATE = "model.generate"
# The staged set turned into a published version in one action
# (docs/for-developers/modules/connect-and-model/features/model-editor.md ME5)
MODEL_COMMIT = "model.commit"
MODEL_DISCARD = "model.discard"
# Portability (docs/for-developers/modules/connect-and-model/features/share-a-model.md)
MODEL_EXPORT = "model.export"
MODEL_IMPORT = "model.import"
MODEL_UPGRADE = "model.upgrade"

# ── Model links (docs/for-developers/modules/connect-and-model/features/stitch-models.md)
# ──────────────────────────────────────────
# ── Projection templates (docs/for-developers/modules/ask/features/projections.md)
PROJECTION_TEMPLATE_CREATE = "projection_template.create"
PROJECTION_TEMPLATE_PUBLISH = "projection_template.publish"
PROJECTION_TEMPLATE_DELETE = "projection_template.delete"

MODEL_LINK_DECLARE = "model_link.declare"
MODEL_LINK_REMOVE = "model_link.remove"
MODEL_LINK_COMMIT = "model_link.commit"
MODEL_LINK_DISCARD = "model_link.discard"

# ── Thinkings (docs/for-developers/modules/ask/spec.md ·
# docs/for-developers/modules/ask/features/streaming-and-the-workflow.md) — the run behind a session reply or a task ──
THINKING_OPEN = "thinking.open"  # a thinking started, under which agent, for whom
THINKING_FINISH = "thinking.finish"  # succeeded | failed, with duration
THINKING_CANCEL = "thinking.cancel"  # stopped by the user; cascades to children
THINKING_DELEGATE = "thinking.delegate"  # a step opened a child thinking (docs/for-developers/modules/work/spec.md)
THINKING_RESUME = "thinking.resume"  # a clarification was answered

# ── Projects (docs/for-developers/modules/work/spec.md) ────────────────────────────────────────────────────
PROJECT_CREATE = "project.create"
PROJECT_UPDATE = "project.update"
PROJECT_ARCHIVE = "project.archive"
PROJECT_UNARCHIVE = "project.unarchive"  # archiving is reversible, and the way back is its own fact
PROJECT_STAFF = "project.staff"
PROJECT_UNSTAFF = "project.unstaff"
PROJECT_DELETE = "project.delete"

# ── Tasks — the assignable unit of work (docs/for-developers/modules/work/spec.md) ─────────────────────────
TASK_CREATE = "task.create"
TASK_UPDATE = "task.update"
TASK_ASSIGN = "task.assign"
TASK_UNASSIGN = "task.unassign"
TASK_START = "task.start"
TASK_NEEDS_INPUT = "task.needs_input"
TASK_ANSWER = "task.answer"
TASK_BLOCK = "task.block"
TASK_DEPEND = "task.depend"
TASK_UNDEPEND = "task.undepend"
TASK_RESULT = "task.result"  # the assignee posted a result → review
TASK_ACCEPT = "task.accept"  # a human accepted it → done. Agents may not.
TASK_REJECT = "task.reject"  # the note becomes a new thought on the same task
TASK_CANCEL = "task.cancel"
TASK_DELETE = "task.delete"

# ── Agents as principals (docs/for-developers/modules/work/spec.md) ────────────────────────────────────────
AGENT_CREATE = "agent.create"
AGENT_UPDATE = "agent.update"
AGENT_PAUSE = "agent.pause"
AGENT_RESUME = "agent.resume"
AGENT_RETIRE = "agent.retire"
AGENT_DELETE = "agent.delete"
AGENT_SPAWN = "agent.spawn"  # an agent created an agent; actor_kind = agent
AGENT_SET_DEFAULT = "agent.set_default"  # the graph's default agent

# ── Workflows library (docs/for-developers/modules/agents/spec.md) ────────────────────────────────────
WORKFLOW_PROMOTE = "workflow.promote"  # a served plan became a library entry

# ── Datasets / ingestion (docs/for-developers/modules/bring-data-in/features/load-data.md)
# ────────────────────────────────────────────
DATASET_IMPORT = "dataset.import"

# ── Setup ─────────────────────────────────────────────────────────────────────
SETUP_COMPLETE = "setup.complete"
SETUP_SKIP = "setup.skip"
SETUP_RESET = "setup.reset"

# ── Auth + identity (no graph_id) ─────────────────────────────────────────────
AUTH_REGISTER = "auth.register"
AUTH_LOGIN = "auth.login"
AUTH_LOGIN_FAILED = "auth.login_failed"
AUTH_LOGOUT = "auth.logout"
AUTH_REFRESH = "auth.refresh"
AUTH_PASSWORD_CHANGE = "auth.password_change"
AUTH_USERNAME_CHANGE = "auth.username_change"
# Personal access tokens
# (docs/for-developers/modules/identity-and-access/features/personal-access-tokens.md).
# Use is not an event — `last_used_at` on the row carries it; a refusal is,
# because a refusal is a signal (PT8).
TOKEN_CREATE = "token.create"
TOKEN_REVOKE = "token.revoke"
TOKEN_REFUSED = "token.refused"

# ── Query executions ──────────────────────────────────────────────────────────
QUERY_EXECUTE = "query.execute"

# ── Explorer node expand / traversal (docs/for-developers/modules/explore/features/graph-canvas.md)
# ────────────────────────────────
GRAPH_EXPAND = "graph.expand"

# ── Query sessions (docs/for-developers/modules/ask/spec.md) ──────────────────────────────────────────────────
SESSION_CREATE = "session.create"
SESSION_UPDATE = "session.update"  # agent change, with the diff (docs/for-developers/modules/agents/spec.md)
SESSION_DELETE = "session.delete"

# ── Explorer canvases (docs/for-developers/modules/explore/features/canvases.md)
# ───────────────────────────────────────────────
CANVAS_CREATE = "canvas.create"
CANVAS_UPDATE = "canvas.update"
CANVAS_DELETE = "canvas.delete"

# ── System-emitted events (actor_type=system) ─────────────────────────────────
SYSTEM_CONNECTION_HEALTH_CHECK = "system.connection_health_check"
SYSTEM_CONNECTION_RECONNECT = "system.connection_reconnect"
SYSTEM_INTROSPECT_COMPLETE = "system.introspect_complete"


# ── Target kinds (free-form strings, but enumerated for consistency) ─────────
TARGET_GRAPH = "graph"
TARGET_CONNECTION = "connection"
TARGET_MEMBER = "member"
TARGET_LLM = "llm_provider"
TARGET_SKILL = "skill"
TARGET_MODEL = "graph_model"
TARGET_MODEL_LINK = "model_link"
TARGET_PROJECTION_TEMPLATE = "projection_template"
TARGET_DATASET = "dataset"
TARGET_USER = "user"
TARGET_QUERY = "query"
TARGET_SESSION = "session"
TARGET_CANVAS = "canvas"
TARGET_PROJECT = "project"
TARGET_TASK = "task"
TARGET_AGENT = "agent"
TARGET_THINKING = "thinking"
TARGET_WORKFLOW = "workflow"
TARGET_TOKEN = "personal_access_token"
