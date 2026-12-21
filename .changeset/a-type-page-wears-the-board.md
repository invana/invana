---
"invana": minor
---

A node type's page matches its design.

- **One header row.** The type's name, its status and tags, and its label, key and record count sit on one line,
  with **Status**, **Tags**, **Rename** and **Add property** at the right. A deprecated type shows the Deprecated note
  under it. The description line, **Add to assistant** and **Load into** are gone from the header.
- **Extends only when it matters.** A plain type shows an **Extends: none** button that opens the parent and Abstract
  controls; a type that extends another, or is abstract, shows them as before. Inherited properties link to the type
  they come from.
- **Tabs** read Properties, Edge types, History, LinkML, each with its count. The Properties table gains Status and
  Tags columns, and a changed property's Staged cell says what changed (`range string → date`).
- **A property opens in a centred modal** instead of a sheet, with the Role as a segmented choice, the switches
  stacked, the constraint as `from … to …`, and its status and tags.
- **History** shows who with an avatar, when as a relative time, and constraints as `≥ 1900-01-01` rather than raw JSON.
