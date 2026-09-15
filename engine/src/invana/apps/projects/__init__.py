"""Projects — how work inside a graph is organised (docs/for-developers/modules/work/spec.md).

A Project is a container for related tasks, staffed by users and agents. The
**graph** stays the reasoning boundary (agents never cross it); the Project is
organisation, not a permission — Graph membership is the permission, and
staffing only means "appears in the assignee picker for this project's tasks"
(D9: no roles).

A task may exist without a project, so a small graph never needs a "Default
project" it did not ask for.
"""
