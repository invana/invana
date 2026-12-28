---
"invana": patch
---

Before you publish a model, the checks now warn of each World that would lose something it filters on: a property, the place its area is read from, a condition, field or hiding that a type inherits from a parent, or the type or edge type its neighbourhood uses. If you publish anyway, that World refuses every read and says what is gone, until you choose another filter for that type, or tick "Remove the filters that use what is gone" when you edit the World; a condition that uses it is removed whole (`drop_gone` in the API). Saving a World in Studio now sends only what you changed.

When you upgrade, run `invana migrate`, then open each World and check its area, conditions, fields and hidden types against your models.
