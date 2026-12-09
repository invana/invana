---
"invana": minor
"studio": minor
---

**Fix** on a model the assistant's LLM cannot reach no longer opens Access. It writes Invana's step, adding the model at Metadata only to the policy that hides it, into the banner above the composer. **Accept** saves the policy after a fresh sign-in; **Reject** brings the problem back. No LLM is asked. An answer that was kept from a model offers **Retry turn** once the model is reachable. New routes: `POST /api/assistant/sessions/{id}/hidden/fix` and `GET /api/assistant/sessions/{id}/fixes`; a proposal says its `author`. Opening a policy with a model pre-added (`?add-graph=&add-model=`) is gone.
