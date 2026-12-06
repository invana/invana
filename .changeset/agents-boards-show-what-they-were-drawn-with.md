---
"invana": patch
---

The Agents boards show what they were drawn with. The list marks an agent added today as **new**, says since when an agent sends to its LLM and how many runs were refused since, and counts today's runs in the header and the left nav. An agent's job says when it was made from its instructions; Pick a policy says what each covers ("CaseFiles · 3 fields · post_message"); Where it sends lists its LLM, its fallback and its MCP servers in one call; LLM and limits shows the limits in effect and the fallback by name. Runs filter by Today and show a run's total tokens. A run shows its job and cap, its steps by kind, how long it took, where it fell back, each query's rows and time, and its answer. **Stop** moves to `POST /api/agents/runs/{id}/stop` for runs and conversations alike; stopping a run with nothing running is 409 `agent.not_running`.
