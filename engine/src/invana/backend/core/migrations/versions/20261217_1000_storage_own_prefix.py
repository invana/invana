"""Each person's default storage keeps to their own prefix.

An ``invana-storage`` connection made with no prefix lists the whole shared bucket, so every person saw every other's
files; it gains ``users/<owner id>``, and a new ``updated_at`` so a running pool reopens it. Files already at the
bucket's root stay there, unseen until moved.

Revision ID: c56cfc863a18
Revises: 4f7b2d9e6a31
Created: 2026-12-17 10:00:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "c56cfc863a18"
down_revision: str | None = "4f7b2d9e6a31"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        UPDATE connections
        SET config = config || jsonb_build_object('prefix', 'users/' || owner_id::text), updated_at = now()
        WHERE kind = 's3' AND name = 'invana-storage' AND coalesce(config->>'prefix', '') = ''
        """
    )


def downgrade() -> None:
    op.execute(
        """
        UPDATE connections
        SET config = config - 'prefix', updated_at = now()
        WHERE kind = 's3' AND name = 'invana-storage' AND config->>'prefix' = 'users/' || owner_id::text
        """
    )
