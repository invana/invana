---
"invana": minor
---

Tool connectors: a connection can now offer **tools**, named operations with a JSON Schema for their arguments, marked read-only or not. Three kinds are built into the engine: **Email** (send over SMTP; search and read over IMAP, on any mail server), **Webhook** (signed events to one URL) and **MCP server** (any remote MCP server over streamable HTTP, with the `invana[mcp]` extra). **GitHub**, **Gitea** and **Tavily web search** are packages built on the same MCP client (`invana-github`, `invana-gitea`, `invana-tavily`), and a third party's MCP package subclasses `McpConnector` the same way. Addresses inside the host's own networks are refused unless listed in `INVANA_EGRESS_ALLOW`. Allowing, calling and recording tools from Studio arrives in the next slice.
