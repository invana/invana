---
"invana": minor
---

LLM providers are a new connection category. Four kinds are built in: **OpenAI-compatible** (OpenAI, LM Studio, vLLM, LocalAI, or Ollama's `/v1`), **Ollama**, **Anthropic** (install `invana[anthropic]`) and **Claude Agent SDK** (install `invana[claude-agent]`; it ships its own Claude Code CLI and runs with no tools of its own). Both Anthropic kinds sign in with an API key; Sign in with Claude is not offered.

A provider's **LLMs** tab lists each LLM pinned to its exact version, with its context. An LLM is called only once an admin switches it **In use**; it then starts allowed for every role, with a switch per role. **Try** asks an LLM one question and shows the answer with its tokens. **Defaults** sets the LLM for answering questions, drafting models and explaining queries, from the LLMs in use on any provider. Every call is recorded with its LLM and tokens; Usage shows tokens in and out and **Tokens by LLM**. A provider's URL passes the egress check, so a local Ollama or LM Studio needs its host in `INVANA_EGRESS_ALLOW`.
