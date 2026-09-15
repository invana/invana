"""The catalogue — the closed set of steps a plan may name
(docs/for-developers/modules/platform/features/runtime.md §2).

``TASKS`` is the registry: a plan step names a key, and the interpreter
dispatches the callable behind it. Nothing outside this package may add one,
which is what makes the set closed and a plan checkable before it runs.

One module per step group:

| Module | Steps |
|---|---|
| `contract` | what a step is handed and may raise — no steps of its own |
| `intent` | `understand_intent` · `plan_workflow` |
| `query` | `translate_thought` · `validate_query` · `execute_graph_query` · `shape_for_canvas` · `verify_result` |
| `modelling` | `understand_ask` · `propose_model` · `validate_proposal` |
| `work` | `spawn_agent` · `delegate` · `await_delegations` · `create_task` |

The registry keys are the plan vocabulary and are **not** module paths: they
are stored in `thinking_steps.task_key` and read by Studio, so they never
change when a step moves between modules here.
"""

from __future__ import annotations

from invana.runtime.catalogue.contract import (
    CannotAnswer,
    NeedsInput,
    Out,
    RunVars,
    TaskContext,
    TaskFailure,
    assemble_history,
    http_failure,
    labels_in,
    load_grounding,
    offered_skill_ids,
)
from invana.runtime.catalogue.intent import plan_workflow, understand_intent
from invana.runtime.catalogue.modelling import propose_model_task, understand_ask, validate_proposal_task
from invana.runtime.catalogue.query import (
    execute_graph_query,
    shape_for_canvas,
    translate_thought,
    validate_query,
    verify_result,
)
from invana.runtime.catalogue.work import await_delegations, create_task, delegate, spawn_agent

TASKS = {
    "understand_intent": understand_intent,
    "spawn_agent": spawn_agent,
    "delegate": delegate,
    "await_delegations": await_delegations,
    "create_task": create_task,
    "plan_workflow": plan_workflow,
    "verify_result": verify_result,
    "translate_thought": translate_thought,
    "validate_query": validate_query,
    "execute_graph_query": execute_graph_query,
    "shape_for_canvas": shape_for_canvas,
    "understand_ask": understand_ask,
    "propose_model": propose_model_task,
    "validate_proposal": validate_proposal_task,
}

__all__ = [
    "TASKS",
    "CannotAnswer",
    "NeedsInput",
    "Out",
    "RunVars",
    "TaskContext",
    "TaskFailure",
    "assemble_history",
    "await_delegations",
    "create_task",
    "delegate",
    "execute_graph_query",
    "http_failure",
    "labels_in",
    "load_grounding",
    "offered_skill_ids",
    "plan_workflow",
    "propose_model_task",
    "shape_for_canvas",
    "spawn_agent",
    "translate_thought",
    "understand_ask",
    "understand_intent",
    "validate_proposal_task",
    "validate_query",
    "verify_result",
]
