---
"invana": patch
---

Every person now has four built-in assistants, one per product: **Explore** (what was the Assistant, keeping its instructions, LLM, limits, job and conversations), **Model**, **Access** and **Agents**, each made with **Metadata only** as its job. They can be renamed and tuned, never deleted. An agent is offered the tools of its **skills** (`GET /api/agents/skills` lists them; a new agent starts with `graph.read` and `files`), and Access and Agents can read your policies, activity, agents and runs. Every assistant route moved under `/api/assistant` (`POST /api/assistant/sessions` takes `{agent_id, graph?}`; sessions list by `agent` and `graph`), and a run's `source` is `conversation`, `run_it` or `mcp`.
