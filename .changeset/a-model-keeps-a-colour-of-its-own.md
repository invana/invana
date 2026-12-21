---
"invana": minor
---

A model keeps a colour of its own. The engine gives each new model the first of the theme's eight colours no other
model of the Graph has (`hue`), and existing models get theirs in the order they were made, so two models no longer
share a colour by chance. The board, the model and type pages, the trees, Records, Explore and Health all draw it.

Each drift check also stores the labels with nodes that no model declares; the global model serves them
(`undeclared`, with when they were checked), and its tree lists them under **Not in a model** with their counts.

Run `invana migrate` after upgrading.
