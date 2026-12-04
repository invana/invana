---
"invana": patch
---

An agent calls the MCP tools its job names. A run, or a conversation with an agent, offers every tool its job names on your MCP servers beside Invana's own, and each call passes the gateway: the tool's switch in Settings, its switch in the job and a cap on the server, in that order. A call the job leaves off is refused (`access.tool_off`) and shows in Activity as a policy gap; a call that runs is a `tool` step with its arguments, its answer cut at 20,000 characters, and a 30-second limit.
