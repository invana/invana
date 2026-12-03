---
"invana": minor
---

Access policies and agents, in the engine: nothing sees your data until a policy is attached, and every step a run makes is written before it is sent.

- **Policies.** `/api/policies` (platform admin): a policy's Models, Fields (`Model.Type.field`, `Model.Type`, `*.field` or `tag:pii`), Which records, Files and Tools tabs, attached as an agent's **job** or an LLM provider's or MCP server's **cap**. Showing more (a model, path or tool added, a level raised, a job attached, a cap on a Cloud destination) needs a fresh sign-in; narrowing does not. Every change is a `policy_changed` event. The built-in **Metadata only** is read only.
- **Agents.** `/api/agents`: each person's agents, the built-in **Assistant** first with Metadata only as its job. A new agent sees nothing and **Run it** is refused `agent.no_job` until a job is attached. Runs list the engine's counts (steps, refused, tokens) and read "agent deleted" once their agent is gone.
- **The gateway.** Every LLM call, query and tool call of a run is a `run_steps` row with the fields it carried and, encrypted, what it sent. The assistant is shown only the models and fields its job and the LLM's cap both allow, and never above what the Graph's guardrails let people see. Refusals name the side: `access.no_job`, `access.no_cap`, `access.field`, `access.leak`, `access.log_unavailable`.
- **A new LLM provider is capped by Metadata only**, and so is every one already added, so the assistant keeps answering.
- **Check access and Activity.** `GET /api/policies/check` names, per field, path and tool, what the agent gets and which side limited it. `/api/activity/summary` and `/api/activity/events` read the step log; one event shows what was sent behind a fresh sign-in.
- **Evidence pack.** `POST /api/activity/evidence`: the policies, their history and the period's steps by day, hashed and signed with the install's key; `GET /api/activity/evidence/key` lists the keys.
