---
"invana": patch
---

The rules for addresses inside your network now hold at every connection. Apps, webhooks, mail servers, web services and LLM providers are connected only to an address that was checked, so a name that starts to point inside is refused, and the refusal names `INVANA_EGRESS_ALLOW`.

An Anthropic gateway's redirects are no longer followed, as for the other LLM providers. If your gateway answers with a redirect, set the connection's URL to where it points.
