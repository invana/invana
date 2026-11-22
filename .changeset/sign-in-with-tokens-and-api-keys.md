---
"invana": patch
---

People and scripts can sign in to the engine. `invana users create --admin` makes the first admin; `POST /api/auth/login`
returns a 15-minute access token and keeps the session going with a rotating refresh cookie, and `POST /api/auth/logout`
ends it. Signed-in users create, list and revoke API keys (`inv_…`) at `/api/auth/api-keys` for scripts, agents and MCP
clients. A refresh token used twice ends its whole session.
