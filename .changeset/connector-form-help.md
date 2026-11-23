---
"invana": minor
---

A connector's form, when adding a connection and on a connection's Settings tab, is at most 40rem wide and shows each setting's help under it; a connector with five or more settings lays them out in two columns. Beside the form are the connector's summary, its documentation and up to four quick links to the vendor's pages (address format, signing in, running it locally, keys and limits). Every built-in connector's settings now have help text and its manifest has quick links.

Connector manifests take `links.quick` (up to four `{title, url}`). `GET /api/connectors` and `GET /api/connectors/{kind}` return `quick_links`, and `GET /api/connectors/{kind}` returns `address_field`.
