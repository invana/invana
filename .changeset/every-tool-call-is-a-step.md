---
"invana": patch
---

Tool calls, MCP limits and stopping a waiting run:

- **Every tool call that runs is a step.** An allowed call of one of Invana's own tools is now a `tool` step in Agents › Runs, as an approved one already was; a call through `/mcp` too.
- **Stop ends a waiting run.** `POST /api/agents/runs/{id}/stop` stops a run whose turn waits for an approval; its pending request is denied and its step refused `access.request_denied`. It is 409 `agent.not_running` only when no turn is running or waiting.
- **The MCP limit counts tool calls, across every engine process.** `INVANA_MCP_CALLS_PER_MINUTE` counts only `tools/call` per key, in PostgreSQL (`mcp_calls`), so several workers share one count; `initialize`, `tools/list` and notifications no longer count.
- **A tool name taken twice names its packages.** The start fails naming the package that holds the name and the one that claims it again.
