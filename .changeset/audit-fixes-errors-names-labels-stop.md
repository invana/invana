---
"invana": patch
"studio": patch
---

Fixes from a walk through Model, Access and Agents. An engine refusal now shows its own words wherever Studio wraps it, so a taken agent or policy name says so instead of "Something went wrong". Renaming an agent to a name you already use is refused as `agent.name_taken`, not a server error. Adding a property under a name the type already has is refused in the dialog instead of replacing that property. Two concrete node types on one database label make the draft invalid (`type.label_shared`). A policy change that lets nothing more through no longer warns that it does. Stopping or closing Run it stops the run.
