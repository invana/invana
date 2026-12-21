---
"invana": minor
---

The main content makes room for the assistant (Shell › Main content and the assistant).

The assistant beside every product page keeps the width you drag it to, per user, and can now be
dragged up to 960px. It never squeezes the main content under 640px: past that the tree column
folds, then the views column, and both come back as you narrow or close the assistant. A column
you folded yourself stays folded. Every page now sits in a `main` container with two widths,
`@compact/main` (800px) and `@wide/main` (1100px), so pages lay out by the space they have, not
the window's.

The frame follows the design canvas: the header ends at **Assistant** (no theme or full-screen
buttons; the theme is now a menu in the status bar), Model's views column drops Conformance
(open it from Health › Overview), and its foot shows **Access** in place of the two "Later" rows.
