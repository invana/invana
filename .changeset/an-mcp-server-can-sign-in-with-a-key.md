---
"invana": minor
---

An MCP server connection can sign in with an API key.

The built-in **MCP server** connector has a **Sign-in** setting: `oauth` (the default, as before) or `key`.
With `key`, the connection sends its **API key** as `Authorization: Bearer`, for a server that takes a key
it was given, such as a self-hosted one, and Studio hides the sign-in panel. The key is stored encrypted and
never shown. `key` without an API key is refused when the connection is saved.
