---
"invana": patch
---

The assistant's composer picks the **agent**, not the LLM: it lists your agents, the built-in Assistant first, and shows read-only the name of the LLM the agent runs on, with a dot for Private or Cloud, then Send as an icon; clicking it opens the agent's **LLM and limits**. Another agent starts a new conversation. A session starts with `agent_id` and runs on that agent's LLM (else the assistant default); `GET …/assistant/llms` is gone.
