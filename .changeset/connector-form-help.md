---
"invana": minor
---

A connector's form, when adding a connection and on a connection's Settings tab, is at most 40rem wide and shows each setting's help under it, in two columns. Beside the form are the connector's summary, its documentation and up to four quick links to the vendor's pages (address format, signing in, running it locally, keys and limits). Every built-in connector's settings now have help text and its manifest has quick links. A connection's tabs sit in a bar across the page, and **Delete connection** moves from Settings to a new **Advanced** tab.

Connector manifests take `links.quick` (up to four `{title, url}`). `GET /api/connectors` and `GET /api/connectors/{kind}` return `quick_links`, and `GET /api/connectors/{kind}` returns `address_field`.
