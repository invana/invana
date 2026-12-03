---
"invana": patch
---

The sign-in page shows what Invana does as a grid of feature cards: governed AI access, the ontology editor,
the assistant and live boards, and LLM observability. A full-width **Connectors** card below them shows the
connectors with their logos, grouped as graph databases, SQL databases, files, tools and LLM providers.

The logos now live in one Studio package, `@invana-studio/connector-icons`, which the sign-in page and the
connection screens (catalog, form, connection page and list) both use. A connector without a bundled logo still
shows the icon the engine sends.
