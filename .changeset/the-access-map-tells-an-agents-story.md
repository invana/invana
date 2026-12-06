---
"invana": patch
---

The Access map's engine now tells each agent's story: since when it sends to each destination (from its first step there after it left another LLM), its latest refusal with the side and target, and how many of its runs were refused since. An agent's fallback LLM counts as one of its destinations. Each model on a policy carries how many fields it gives above None, with the first few and their levels. `?graph=` narrows the map to the policies with a model in that Graph and their agents; every destination stays. In Studio, Access › Overview gains a Graph filter, a model reads "CaseFiles · 4 fields", a selected model lists each field a policy gives at its level, and a selected agent tells its story: since when it sends to its LLM, how many runs were refused since, and the last refusal. Check access tells the same story: its banner shows when the agent's runs there were refused since it started sending there, with the time and the count.
