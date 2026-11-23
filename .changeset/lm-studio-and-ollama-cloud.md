---
"invana": minor
---

**LM Studio** is a new built-in LLM provider for LM Studio 0.4 or later. It lists only the LLMs LM Studio has downloaded, leaving out embedding models, with each one's context and whether it is loaded, and answers through LM Studio's OpenAI-compatible API. Its API key is optional and needed only when LM Studio's server is set to require tokens.

The **Ollama** provider now takes an optional API key, so it can reach **Ollama Cloud**: set the URL to `https://ollama.com` and give an Ollama API key. Ollama LLMs show their context and whether they are loaded. The LLMs tab marks loaded LLMs with **Loaded**.
