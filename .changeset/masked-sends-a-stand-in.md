---
"invana": minor
---

Masked now sends a stand-in. `find_records` answers the LLM the first 20 matching rows, each value at the level its access gives: Readable sends the value, Masked a stand-in such as `PASSENGER_NAME_1`, and Metadata only nothing. Every match still goes to the person. A field a guardrail masks gets one stand-in per record and reads back as `•••`. The LLM can filter on a stand-in, and an MCP tool gets the real value only when the field is Readable in both the job and that server's cap. Once a conversation has been sent a Readable value, a later step to an LLM or MCP server whose cap hides that field is refused. An earlier answer and the next question go back to the LLM with held values as their stand-ins. On upgrade, a policy that gives a field Readable starts sending its values to the LLMs its cap allows.
