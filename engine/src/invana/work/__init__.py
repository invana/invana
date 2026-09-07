"""Tasks — the assignable unit of work (RFC-057 § 6).

Named ``work`` rather than ``tasks`` on purpose. RFC-057 **D1** keeps two words
that would otherwise collide: a **Task** is what a person writes down and hands
to someone, and a *step* is one attempt of one runtime callable (``task_key``
in code, because RFC-048 kept the Prefect 1:1 mapping). The user-facing noun
wins in the UI; the package name is where the collision is paid, once.

A Task never *runs*. It is **worked through as** thoughts and thinkings, which
is why there is no ``task_runs`` table — invariant R1, applied one level up.
"""
