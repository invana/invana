---
"invana": minor
---

Reads follow the type hierarchy. A QueryPlan on a parent type returns its subtypes' nodes, each named by its own type, on all five graph databases, using each label's index; a World that hides a type hides its subtypes, and a time or geo field set on a parent applies to its subtypes; a guardrail on a parent covers its subtypes; drift no longer reports an abstract type's label as missing. Records and loads see inherited properties, and a load into an abstract type is refused (`load.abstract_type`). The assistant reads each type with its parent and what it inherits, and may propose a type that extends another.
