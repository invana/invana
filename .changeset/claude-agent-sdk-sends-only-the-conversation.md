---
"invana": patch
---

The Claude Agent SDK connection now sends only the conversation. Each call runs the Claude Code CLI in an empty folder of its own, so it no longer sends the engine host's Claude Code memory or file paths. The CLI also no longer makes a second call of its own to name a session. A short Try now costs a few hundred tokens instead of about 7,000.
