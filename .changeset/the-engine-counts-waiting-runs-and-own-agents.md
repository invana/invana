---
"invana": patch
---

Waiting runs, richer tool requests and the engine's agent counts:

- **Runs that wait are filtered and counted.** `GET /api/agents/runs?status=waiting` lists runs whose turn waits for a tool request to be decided, and `totals.waiting` counts them.
- **A request says what it is and where it stands.** `GET /api/assistant/requests` carries each request's `verb`, `destructive`, `turn_n` and `step_id`; the streamed `request` event names the `policy` whose mode for the tool is `ask`.
- **Skills describe their tools.** In `GET /api/agents/skills`, `tools` is now a list of `{name, verb, description}`: each tool's `verb` (`read` · `write`) and what the LLM is told it is for.
- **The engine counts your agents.** `GET /api/agents/counts` answers `{builtin, own}`.
