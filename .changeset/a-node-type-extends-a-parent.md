---
"invana": minor
---

A node type may extend one parent node type of the same model, and may be abstract (no nodes of its own). It inherits its parent's properties: the model answers each type's `extends`, `abstract` and `inherited` properties, the staged diff shows a parent's change on every subtype, and publish creates the inherited indexes and constraints on each concrete subtype's label, warning that an inherited unique property is unique within each label, not across them. A missing parent, a cycle, a redefined inherited property and a second key are refused; a parent cannot be removed while a type extends it. LinkML carries it as `is_a` and `abstract`.
