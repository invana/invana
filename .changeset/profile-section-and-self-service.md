---
"invana": minor
"studio": minor
---

Settings gains **Profile**: a user changes their own display name and password, manages their own API keys, and can deactivate their own account.

The engine adds `PATCH /api/auth/me` (display name only), `POST /api/auth/password` (needs the current password; other sign-ins end, API keys keep working) and `POST /api/auth/deactivate` (the user types their own username). Deactivating ends every sign-in and API key and is a soft delete: the access record keeps the user and an admin can reactivate them. The last active admin is refused with 409 `last_admin`. A display-name change and a self-deactivation are `user_changed` events; a password change is `password_changed`.

Profile also lists the user's own **sign-in activity** (`GET /api/auth/sign-ins`: their sign-ins and the failed attempts that used their username, from the access record), and `GET /api/auth/me` returns `last_admin`, so Studio disables Deactivate for the only active admin.
