---
"invana": patch
---

Settings are checked when Invana starts, and a refusal names the setting to change without showing its value.

- `INVANA_EGRESS_ALLOW` can be a line in `.env`, like every other setting. If you already have such a line, it now takes effect: check that it lists only what you mean to allow.
- A database URL that cannot be parsed, an encryption key that is not a Fernet key, or a public, storage, telemetry or basemap address that cannot be used, stops the start. The telemetry address is checked when telemetry is on.
- With `INVANA_ENV=production`, the development addresses of Studio (`http://localhost:8300`) and of the storage (`http://localhost:9000`) are refused, as the public one is. Before you upgrade, set `INVANA_CORS_ORIGINS` to the address browsers open Studio at, and `INVANA_STORAGE_URL` to your store's address, or to nothing for AWS.
