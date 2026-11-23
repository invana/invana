---
"invana": minor
---

MCP server connections sign in with OAuth only. On the connection form and its Settings tab, **Sign in** opens the server's own sign-in page in a new window; Invana finds the server's authorization server from its metadata, registers itself as a client, and keeps the access and refresh tokens encrypted on the connection. No token is ever typed, shown or returned. The panel shows **Signed in as {account}**, refreshes tokens before they expire, asks to **Sign in again** when the server stops accepting them, and **Sign out** revokes them at the server when it can. A server that takes no client registration asks for a client ID and secret registered there. A server that offers no OAuth is refused.

Breaking: the `token` and `headers` settings of `mcp-server` connections are gone. Existing MCP connections show **Sign in again**. Set `INVANA_PUBLIC_URL` to the address browsers reach the engine at; production refuses the default. Tavily keeps its API key, now the `api_key` setting. GitHub, Gitea, MongoDB and InfluxDB 3 are listed as **Coming soon** and cannot be added yet; the `invana-github` and `invana-gitea` packages are removed.
