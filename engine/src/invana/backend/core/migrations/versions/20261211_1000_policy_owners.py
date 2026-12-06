"""Access policies are their person's.

``access_policies.owner_id``: null only for the built-in **Metadata only**; a policy's name is unique per person. A
policy made before this goes to the person whose agent or connection it is attached to, else the first platform
admin, else the first user.

Revision ID: 3c1d8e5a7b42
Revises: 7759f0af2945
Created: 2026-12-11 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "3c1d8e5a7b42"
down_revision: str | None = "7759f0af2945"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("access_policies", sa.Column("owner_id", sa.Uuid(), nullable=True))
    op.execute(
        """
        UPDATE access_policies p SET owner_id = COALESCE(
            (SELECT a.user_id FROM policy_attachments t JOIN agents a ON a.id = t.agent_id
              WHERE t.policy_id = p.id LIMIT 1),
            (SELECT c.owner_id FROM policy_attachments t JOIN connections c ON c.id = t.connection_id
              WHERE t.policy_id = p.id LIMIT 1),
            (SELECT id FROM users WHERE is_platform_admin ORDER BY created_at LIMIT 1),
            (SELECT id FROM users ORDER BY created_at LIMIT 1)
        )
        WHERE NOT p.builtin
        """
    )
    op.execute("DELETE FROM access_policies WHERE NOT builtin AND owner_id IS NULL")
    op.create_foreign_key(
        op.f("fk_access_policies_owner_id_users"), "access_policies", "users", ["owner_id"], ["id"], ondelete="CASCADE"
    )
    op.create_index(op.f("ix_access_policies_owner_id"), "access_policies", ["owner_id"])
    op.drop_constraint(op.f("uq_access_policies_name"), "access_policies", type_="unique")
    op.create_unique_constraint(op.f("uq_access_policies_owner_id_name"), "access_policies", ["owner_id", "name"])
    op.create_check_constraint(op.f("ck_access_policies_owner"), "access_policies", "builtin = (owner_id IS NULL)")


def downgrade() -> None:
    op.drop_constraint(op.f("ck_access_policies_owner"), "access_policies", type_="check")
    op.drop_constraint(op.f("uq_access_policies_owner_id_name"), "access_policies", type_="unique")
    op.execute(  # a name two people share is made unique again
        """
        UPDATE access_policies p SET name = p.name || ' · ' || right(p.id::text, 12)
        WHERE EXISTS (SELECT 1 FROM access_policies q WHERE q.name = p.name AND q.id <> p.id) AND NOT p.builtin
        """
    )
    op.create_unique_constraint(op.f("uq_access_policies_name"), "access_policies", ["name"])
    op.drop_index(op.f("ix_access_policies_owner_id"), table_name="access_policies")
    op.drop_constraint(op.f("fk_access_policies_owner_id_users"), "access_policies", type_="foreignkey")
    op.drop_column("access_policies", "owner_id")
