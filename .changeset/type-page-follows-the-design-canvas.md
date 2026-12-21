---
"invana": minor
---

A type's page follows the design canvas.

- Under the name, the label, the key, the parent and the engine's count of the type's records, linking to them;
  **Load into *type*** opens Upload on the type.
- Underline tabs: **Properties**, **Edge types** (the model's edge types with the type at an end), **LinkML** (the
  type alone, as the engine exports it, with Copy) and **History**.
- Properties have a **Role**: *geo · latitude* and *geo · longitude* are the type's geo, set from a property; the
  Latitude and Longitude pickers are gone. A World still picks its own time property.
- The Staged column says what the draft changed. Inherited properties show their index on this type and their role.
- A property opens in a sheet at the right, with its Role, a constraint (least to most, earliest to latest), Remove
  and Revert to the active version.
- Status and tags are no longer shown on a type's page.
- `GET …/models/{model}/export?format=linkml&type=` exports one node or edge type.
