---
"invana": patch
---

Seams for a package that composes Invana:

- **Sign-in returns to the whole link.** Studio's sign-in sends the person back to the page that asked for it with
  its query and hash kept, so a deep link that carries its state in the query survives signing in.
- **Studio's route map is exported.** `web/routes` (with `web/session`, `web/query` and `web/index.css`) lets another
  app compose Studio's routes with its own before it makes the router.
- **An extension entry point may name a module.** `invana.extensions` takes `package.module` (its `register` is
  called) as well as `package.module:register`.
