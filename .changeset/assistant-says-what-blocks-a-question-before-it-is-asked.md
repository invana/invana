---
"studio": minor
"invana": minor
---

The assistant says what would refuse a question before it is asked.

A new `GET /api/assistant/ready?agent=` reads whether the agent has an LLM to think with, whether that LLM takes tools, whether the agent has a job and whether the LLM has a cap. The panel shows each as an alert above the composer with its fix (Pick an LLM, Change the LLM, Attach a job, Attach a cap), and the header's `blocked` badge counts them with what a policy hides.
