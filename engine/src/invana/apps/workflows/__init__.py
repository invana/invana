"""The workflow library — reusable plans, referenced by agents (docs/for-developers/modules/agents/spec.md).

Three words that are easy to confuse, kept apart here and everywhere:

**Workflow** (this module)
    A library entry, `key@version`: an ordered plan tail with bindings. Reused
    by any agent whose envelope lists it. Read-only in MVP — the one write is
    *Promote a plan…*, which turns a plan that served into a new entry.

**Envelope** (:mod:`invana.apps.agents.envelope`)
    Per-agent policy: which workflows it may select, plus the allow-list, the
    pinned args and the budgets that bound whatever it selects.

**Plan** (``thinkings.plan``)
    One thinking's instance of a workflow, validated ⊆ envelope at dispatch.

Authoring a workflow from scratch is out of MVP (`mvp.md` § *Not in MVP*):
a spec drives dispatch, so authoring is an execution surface and needs its own
threat model. A canvas is not a loophole in that
(docs/for-developers/modules/explore/features/selection-and-the-panel.md).
"""
