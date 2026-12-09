---
"invana": minor
"studio": minor
---

Guardrails are gone; a policy's Sealed level takes their place.

The owner sees every value, and a policy limits agents, LLMs and tools. Its field ladder now starts at **Sealed**, below Hidden: nothing is sent, and the agent's reads never use the field. A read that names a Sealed field, or that runs through a World or a Which records filtering on one, is refused `access.field`. A policy whose Which records filters on a field it seals is refused `policy.invalid`; its Models tab flags the field and the filter, offers **Make it Hidden** and **Remove the filter**, and holds Save until one is picked.

Removed: the Guardrails page and every `/guardrails` endpoint, `plan.guarded`, the `guardrail_changed` event, the Guardrails section in History and Search, a policy's people ceiling (`PolicyOut.people`), and `•••` masking. `GET /graphs/{graph}/tags` stays.
