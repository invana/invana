---
"invana": patch
---

Raising a cap opens only what it lists, from the cap as it stands.

- **Only what it names:** fields that the cap's other rules or a subtype would move with a raise are held where they
  are, and shown. A field that can't be raised on its own stays closed, and Check access says why.
- **The cap as it stands:** when the cap has changed since the page loaded it, it is read again before the list is
  shown.
- **API:** `POST /api/policies/{id}/impact` takes `?version=`, and refuses `409 policy.gains_changed` when the policy
  has changed since that version. Check access's `raise` answers `version`, `kept` and `blocked`.
