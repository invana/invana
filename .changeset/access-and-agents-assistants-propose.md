---
"invana": patch
---

The **Access** and **Agents** assistants now propose changes you accept or reject, step by step, as with model changes: Access gains the skill `access.propose` (create a policy, change its tabs, attach or detach it as an agent's job) and Agents `agents.propose` (create or change an agent). Accepting applies the step as you, through the same save, attach and detach as by hand, with a fresh sign-in where those need one; a step whose policy or agent changed since it was proposed turns stale and changes nothing. An assistant never proposes a change to itself or its own job: that step is refused `access.self`. `propose` offers only the kinds of the agent's skills.
