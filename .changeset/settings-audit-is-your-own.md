---
"invana": patch
---

Settings has Audit: your own security and change events, not the platform's.

Settings › Audit lists your sign-ins, key and connection changes and the proposal steps you accepted, newest first, with
Action and Outcome filters. It reads `GET /api/access/audit`, which returns only the caller's events and never a tool
call. The Access record screen and its entry in the user menu are gone, and so is the Admin group in Settings: the platform
record is read through `GET /api/access/events` by a platform admin.
