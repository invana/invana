"""Action vocabulary for audit events (RFC-018 § Action vocabulary).

Hierarchical dotted-path strings keyed by feature area. Callers should
reference these constants rather than passing strings so the vocabulary stays
greppable and a renamed action surfaces as a compile-time miss.

New actions go here as services land. Keep the prefix consistent with the
feature area so `?action_prefix=skill.` continues to work in the read API.
"""

from __future__ import annotations

# ── Graph container (RFC-017) ─────────────────────────────────────────────────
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
# Backend version compatibility (RFC-022)
CONNECTION_VERSION_DETECTED = "connection.version_detected"
CONNECTION_COMPATIBILITY_DOWNGRADE = "connection.compatibility_downgrade"
CONNECTION_VERSION_ACKNOWLEDGE = "connection.version_acknowledge"
CONNECTION_VERSION_DECLARE = "connection.version_declare"

# ── Members ───────────────────────────────────────────────────────────────────
# Membership is binary post-RFC-023; the owner is added once at graph creation.
# Role-change / removal / invitation actions were removed with the feature.
MEMBER_ADD = "member.add"

# ── LLM providers (RFC-018 § 2.6) ─────────────────────────────────────────────
LLM_CREATE = "llm.create"
LLM_UPDATE = "llm.update"
LLM_DELETE = "llm.delete"
LLM_PING = "llm.ping"
LLM_SET_DEFAULT = "llm.set_default"
LLM_TRANSLATE = "llm.translate"  # NL → query mapping (RFC-030); target = session

# ── Skills ────────────────────────────────────────────────────────────────────
SKILL_CREATE = "skill.create"
SKILL_UPDATE = "skill.update"
SKILL_DELETE = "skill.delete"
# The model reported following the skill on a step (RFC-057 § 8.3 — a
# self-report, labelled as one; ``skill.invoke`` needs executable skills).
SKILL_APPLY = "skill.apply"

# ── Graph models (modeller; RFC-019) ──────────────────────────────────────────
MODEL_CREATE = "model.create"
MODEL_UPDATE = "model.update"
MODEL_DELETE = "model.delete"
MODEL_ACTIVATE = "model.activate"
MODEL_GENERATE = "model.generate"  # NL → proposed model written to a draft (RFC-031); target = session

# ── Thinkings (RFC-048 / RFC-055) — the run behind a session reply or a task ──
THINKING_OPEN = "thinking.open"  # a thinking started, under which agent, for whom
THINKING_FINISH = "thinking.finish"  # succeeded | failed, with duration
THINKING_CANCEL = "thinking.cancel"  # stopped by the user; cascades to children
THINKING_DELEGATE = "thinking.delegate"  # a step opened a child thinking (RFC-057 § 7.2)
THINKING_RESUME = "thinking.resume"  # a clarification was answered

# ── Projects (RFC-057 § 5) ────────────────────────────────────────────────────
PROJECT_CREATE = "project.create"
PROJECT_UPDATE = "project.update"
PROJECT_ARCHIVE = "project.archive"
PROJECT_STAFF = "project.staff"
PROJECT_UNSTAFF = "project.unstaff"
PROJECT_DELETE = "project.delete"

# ── Tasks — the assignable unit of work (RFC-057 § 6) ─────────────────────────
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

# ── Agents as principals (RFC-057 § 4) ────────────────────────────────────────
AGENT_CREATE = "agent.create"
AGENT_UPDATE = "agent.update"
AGENT_PAUSE = "agent.pause"
AGENT_RESUME = "agent.resume"
AGENT_RETIRE = "agent.retire"
AGENT_DELETE = "agent.delete"
AGENT_SPAWN = "agent.spawn"  # an agent created an agent; actor_kind = agent
AGENT_SET_DEFAULT = "agent.set_default"  # the Atlas's default agent

# ── Workflows library (RFC-051 § 11.9 D-E) ────────────────────────────────────
WORKFLOW_PROMOTE = "workflow.promote"  # a served plan became a library entry

# ── Datasets / ingestion (RFC-020) ────────────────────────────────────────────
DATASET_IMPORT = "dataset.import"

# ── Setup wizard ──────────────────────────────────────────────────────────────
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

# ── Query executions ──────────────────────────────────────────────────────────
QUERY_EXECUTE = "query.execute"

# ── Explorer node expand / traversal (RFC-035) ────────────────────────────────
GRAPH_EXPAND = "graph.expand"

# ── Query sessions (RFC-024) ──────────────────────────────────────────────────
SESSION_CREATE = "session.create"
SESSION_UPDATE = "session.update"  # agent change, with the diff (RFC-051 D-A)
SESSION_DELETE = "session.delete"

# ── Explorer canvases (RFC-043) ───────────────────────────────────────────────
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
