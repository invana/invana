---
"invana": minor
---

A tool connection's page shows its **Tools**: each with a Read, Write or Destructive badge and an Allow switch. Read tools are allowed by default; an admin switches write tools on, or goes back to the defaults. **Try** calls an allowed tool from a form built from its input schema and shows the result. Every call is written to the access record as **Tool called**, with the keys of its arguments, never their values; changing the allowed tools is recorded as a connection change. New endpoints: `GET`/`PATCH /api/connections/{id}/tools` and `POST /api/connections/{id}/tools/{name}/call`.
