---
"invana": minor
---

When an agent's job or its LLM's cap keeps a model or type from the LLM, Invana now says so instead of leaving the LLM to guess. A session answers `hidden`: each model the policy leaves out, the side (job or cap) and the policy. A turn whose reads hit something hidden starts its answer with a `hidden` block, and each hidden read is a refused step, `access.hidden`, naming the policy. The LLM is told only one fixed sentence, never a name or a count, and a proposal on a hidden model is not found.
