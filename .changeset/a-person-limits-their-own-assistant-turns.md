---
"invana": minor
---

A person limits their own assistant turns.

Settings › Assistant gains **Longest answer** (`max_tokens`, 256 to 32,000) and **Most tool calls in a
turn** (`max_steps`, 1 to 40), each with the install default and range beside it, a Default or Overridden
badge and a Reset. The turn loop uses the person's values, else `INVANA_ASSISTANT_MAX_TOKENS` and
`INVANA_ASSISTANT_MAX_STEPS`; a value out of range is refused (422) and changes nothing. A link opens
Conversations.

The default LLM for each job is now the person's own: `llm_defaults` is keyed by person and job, anyone
signed in sets theirs, and the `assistant` job refuses an LLM that takes no tools. The rows moved from
Connections › LLM provider › LLMs to Settings › Assistant.
