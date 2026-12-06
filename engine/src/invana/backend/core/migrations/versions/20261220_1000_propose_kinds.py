"""Policy and agent proposals.

The built-in **Access** gains the skill ``access.propose`` and **Agents** ``agents.propose``, each after its read
skill (or last, when a person took that one off), so they propose policies and agents.
``assistant_proposals.graph_id`` becomes nullable: a proposal of policy or agent steps is on no Graph.

Revision ID: 9c9b1ee43fd1
Revises: 4b7e2c9a1d63
Created: 2026-12-20 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "9c9b1ee43fd1"
down_revision: str | None = "4b7e2c9a1d63"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

GAINED = [("access", "access.read", "access.propose"), ("agents", "agents.read", "agents.propose")]


def upgrade() -> None:
    bind = op.get_bind()
    for key, after, gained in GAINED:
        bind.execute(
            sa.text(
                "UPDATE agents SET skills = CASE WHEN array_position(skills, :after) IS NULL "
                "THEN array_append(skills, :gained) "
                "ELSE skills[1 : array_position(skills, :after)] || ARRAY[:gained] "
                "|| skills[array_position(skills, :after) + 1 :] END "
                "WHERE builtin_key = :key AND NOT (:gained = ANY(skills))"
            ),
            {"key": key, "after": after, "gained": gained},
        )
    op.alter_column("assistant_proposals", "graph_id", existing_type=sa.Uuid(), nullable=True)


def downgrade() -> None:
    op.execute("DELETE FROM assistant_proposals WHERE graph_id IS NULL")
    op.alter_column("assistant_proposals", "graph_id", existing_type=sa.Uuid(), nullable=False)
    bind = op.get_bind()
    for _, _, gained in GAINED:
        bind.execute(sa.text("UPDATE agents SET skills = array_remove(skills, :gained)"), {"gained": gained})
