"""Projects — how work inside an Atlas is organised (RFC-057 § 5).

A Project is a container for related tasks, staffed by users and agents. The
**Atlas** stays the reasoning boundary (agents never cross it); the Project is
organisation, not a permission — Atlas membership is the permission, and
staffing only means "appears in the assignee picker for this project's tasks"
(D9: no roles).

A task may exist without a project, so a small Atlas never needs a "Default
project" it did not ask for.
"""
