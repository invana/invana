---
"invana": minor
---

LLM providers can now hold a conversation with tools (`converse`), which the assistant will run on. Anthropic, OpenAI-compatible servers, Ollama and LM Studio send tools and read back the tool calls. `GET /api/connections/{id}/llms` now says whether each LLM takes tools (`tools`). An LLM that takes none, such as one on the Claude Agent SDK, is refused when it is offered tools (`llm.no_tools`). Try is unchanged; it sends text only.

The Claude Agent SDK connection now asks which **Credential** it holds: an Anthropic API key, or a token from `claude setup-token`. On each call the engine sets it in the Claude Code process's environment as `ANTHROPIC_API_KEY` or `CLAUDE_CODE_OAUTH_TOKEN`.
