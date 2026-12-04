---
"invana": patch
"studio": patch
---

A bug pass over Model, Access and Agents. The top bar's breadcrumb names the agent, run or policy instead of "An agent", "A run" or "A policy". Model pages no longer log a hydration error. Run it lists every tool call by name, with its arguments. A stopped run keeps how long it ran, even when nothing else was left to time it. A draft that stages nothing against the active version is not published (`version.nothing_staged`), and Publish says so. Conversations from before agents count as the Assistant's runs instead of reading "agent deleted". The limit note says "tool calls", as the agent's form does.
