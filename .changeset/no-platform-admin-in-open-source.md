---
"invana": minor
---

The open-source edition has no platform admin: no user holds a privilege over another.

The Admin page, `GET/POST/PATCH /api/users`, `GET /api/access/events`, `invana users create --admin` and
`invana users set-admin` are gone, and so are `is_platform_admin` on a user and `last_admin` on `GET /api/auth/me`; a
migration drops `users.is_platform_admin`. The operator manages users from the shell with `invana users create`,
`set-password` and `set-active`, and each person reads their own events in Settings › Audit. Studio shows the reason
whenever the engine refuses a change as a conflict, so an extension's refusal reads as it wrote it.
