---
"invana": patch
---

Agents pages read the engine's counts, and the assistant says why it waits:

- **Skills show each tool's verb and what its job sets.** An agent › Skills lists every tool of every skill with its verb (`read` · `write`) and **Its job**: Allow, Ask or Deny.
- **Agents counts come from the engine.** The Agents header's built in · your own reads `GET /api/agents/counts`.
- **Runs filter and count waiting runs.** Agents › Runs has a **Waiting for you** status and counts the runs that wait.
- **Every conversation run opens its conversation.** A run's **Open the conversation** works for Access and Agents conversations too, opening the product it was asked in.
- **A question is not dropped while another product answers.** The composer is held and says which product is still answering.
- **The approval card in a run is its step's.** A waiting step shows its own request, with its verb and destructive mark; the panel places requests by their turn.
- **The no-LLM message names what is missing.** It says no LLM is switched on and where to switch one on, Settings › Connections › an LLM provider › LLMs.
