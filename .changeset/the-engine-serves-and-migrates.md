---
"invana": patch
---

The engine runs again on a new core. `invana serve` starts the API, `invana migrate` brings the Postgres app database
to the newest revision, and `GET /health` and `GET /health/ready` report the process and its database. Every error
response is problem+json with a stable `code` and the request's `X-Request-ID`; logs are structured (console or JSON)
and OpenTelemetry traces are one setting away (`INVANA_TELEMETRY_ENABLED`).
