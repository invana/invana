---
"invana": patch
---

Saving an access policy asks for a fresh sign-in whenever the save lets an agent see more, judged by what every field,
path and record filter ends up with across all rows, by the precedence a run uses. A save that lets it see no more does
not ask.

- **API keys:** a key is never a fresh sign-in, so a script that saves a policy that shows more is refused
  `401 auth.reauth_required`.
