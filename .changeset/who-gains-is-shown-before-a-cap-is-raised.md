---
"invana": minor
---

Raising a cap from Access › Check access first shows everyone who gains.

- **Who gains what:** every destination the cap is on, each agent that sends there, and what it would gain or why it
  gains nothing. An agent that only falls back there, only sends there from an older conversation, or has the cap as
  its job is marked as that.
- **Files:** each path says how many files open to each agent, or that they could not be counted.
- **Confirming:** nothing changes until the list shown is confirmed. When who gains has changed meanwhile, the new list
  is shown and waits to be confirmed.
- **Only what was refused:** a raise opens what the cap refused to this agent's runs, no further than its job gives.
  When there is nothing to raise, as with **Metadata only**, Check access says why.
- **API:** `POST /api/policies/{id}/impact` answers `{seen, raises, fresh, gains}` instead of a list.
  `PUT /api/policies/{id}` takes `?seen=`, and refuses `409 policy.gains_changed` when that list no longer holds.
- **Fixed:** Check access opens on the LLM provider an agent names even when that provider can't be reached.
