---
"invana": minor
---

A board can have a story. Asked to tell it, the assistant writes up to 12 steps over the board: a caption, the panel in focus, the records to light (by position, which the engine resolves to the records read there) and where a canvas or map looks. A caption holds no number of its own: its figures are references the engine resolves on every read, and a number written out, a reference to a panel or measure the board lacks, a step on a panel that is not there, or a camera on a table is refused with every other issue (`story.*`). A board's read answers its story, each step with its resolved figures and the records lit; a step whose records the new read no longer holds says it is gone and lights nothing. A patch that would remove a panel a step names is refused. Routes `GET`, `PUT` and `DELETE …/boards/{board}/story`; the assistant's `tell_story` tool.
