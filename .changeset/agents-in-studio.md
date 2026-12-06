---
"invana": minor
---

Agents is a product in Studio, next to Explore and Model, and it is there with or without a Graph open.

- **Agents**: your agents in every Graph, the Assistant first. Each row shows its job (or **Sees nothing**), its LLM, its runs in the last 30 days and its last run. **New agent** opens a modal with a name, instructions in the full editor, and the LLM. Only LLMs that take tools are listed, with each one's cap.
- **An agent** has four tabs:
  - **Instructions**, with a policy to pick while it sees nothing.
  - **Access**: what its job lets it see and call, where it sends and what each cap lets through, and the step that will be refused.
  - **LLM and limits**: the LLM, the fallback, tool calls, answer length and tokens in one run.
  - **Runs**.
- **Run it** runs the agent once in a Graph you pick, and streams its steps. It is off until a policy is attached.
- **Runs**: every agent's runs, filtered by agent, status and where the run came from. A run opens its trace on a Gantt, and a step opens in a sheet that shows why it was refused and what was sent.
- Attaching a policy and reading what a step sent ask you to sign in again when your last sign-in is older than five minutes.
