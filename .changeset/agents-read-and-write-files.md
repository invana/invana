---
"invana": patch
---

An agent lists, reads and writes files in the paths its job gives. A run, or a conversation with an agent, offers `list_files`, `read_file` and `write_file` over your file stores when its job gives a path there, and each call passes the gateway: the store's switch in Settings, the path in the job and, for a read, the path in the LLM's cap. A None path, or one the cap holds back, is refused (`access.path`); a read answers UTF-8 text, 20,000 characters at a time. Once a conversation has read a file, a tool call to a server whose cap does not read that path is refused, so file text never reaches a destination you have not opened to it. Raising an MCP server's cap on a path now shows that its tool calls may follow a read of it. Every write can be undone for 30 days from its event in Access › Activity. A store's file listing now holds every file, not only CSV and JSON.
