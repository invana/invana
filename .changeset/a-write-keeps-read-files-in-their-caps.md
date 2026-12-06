---
"invana": patch
---

An agent can no longer copy a file it has read to a path that a less-capped destination reads. Once a conversation has read a file, a write to a path that any of your LLM providers' or MCP servers' caps reads is refused (`access.path`, on the cap side) when that cap does not also read the file that was read.
