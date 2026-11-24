---
"invana": minor
---

Records are merged. Pick two to ten records of a type in Studio and **Merge** them: choose the record that keeps its key and, per property, whose value it keeps; the preview counts the edges moved to it and the ones dropped (it already had them, or they would join it to itself). Edges of types the model does not declare refuse the merge before anything is written. A merge is a load of its own, and Undo load brings the merged records and their edges back. The same is `invana records merge` and `POST …/models/{model}/types/{type}/records/merge`.
