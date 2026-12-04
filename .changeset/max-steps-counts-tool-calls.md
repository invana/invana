---
"invana": patch
---

"Tool calls in one run" (`max_steps`) now counts tool calls, as its label says, not rounds of the LLM: a call asked for past the limit is not run, and the LLM is told so. Once a turn is at its limit, the LLM is told it can call no more tools and is asked to answer with what it has and say what it could not finish, so an answer at the limit is far less often empty.
