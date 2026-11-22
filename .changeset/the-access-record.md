---
"invana": patch
---

Invana keeps an access record. Every sign-in, failed sign-in, sign-out, reused session token, API key created or revoked,
and every refused request is written with who, when, from where and its request id. Admins read it at
`GET /api/access/events` and in Studio under **Access record** in the user menu, filtered by action, newest first. A
recorder failure never blocks a sign-in.
