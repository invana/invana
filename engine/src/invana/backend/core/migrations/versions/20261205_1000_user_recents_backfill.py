"""Fill each person's recent work from what the engine already kept: their last places and the boards they read.

Without it, search opens empty until pages are opened again. A place's item is keyed as ``recent_item`` keys it (the
section and the ids it needs); a board read is a ``board`` item opened when it was read. The 50 newest per person are
kept, as a put keeps them. The downgrade leaves the rows: they are recent work; the table's own downgrade drops them.

Revision ID: 7a4c9e2d6b18
Revises: 5d2b8e7f1c34
Created: 2026-12-05 10:00:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "7a4c9e2d6b18"
down_revision: str | None = "5d2b8e7f1c34"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

COLUMNS = "user_id, graph_id, item, area, section, board_id, model_id, type_key, record_key, load_id, world_id"

ITEM = """
CASE section::text
    WHEN 'board' THEN 'board:' || board_id::text
    WHEN 'model' THEN 'model:' || model_id::text
    WHEN 'type' THEN 'type:' || model_id::text || ':' || type_key::text
    WHEN 'type_records' THEN 'type_records:' || model_id::text || ':' || type_key::text
    WHEN 'record' THEN 'record:' || model_id::text || ':' || type_key::text || ':' || record_key
    WHEN 'load' THEN 'load:' || load_id::text
    WHEN 'world' THEN 'world:' || coalesce(world_id::text, 'default')
    ELSE section::text
END
"""


def upgrade() -> None:
    op.execute(f"""
        INSERT INTO user_recents ({COLUMNS}, pinned, opened_at)
        SELECT * FROM (
            SELECT user_id, graph_id, {ITEM} AS item, area, section, board_id, model_id, type_key, record_key,
                   load_id, world_id, false, visited_at
            FROM user_places
        ) places
        WHERE item IS NOT NULL
        ON CONFLICT DO NOTHING
    """)
    op.execute(f"""
        INSERT INTO user_recents ({COLUMNS}, pinned, opened_at)
        SELECT r.user_id, b.graph_id, 'board:' || b.id::text, 'explore'::place_area, 'board'::place_section, b.id,
               NULL, NULL, NULL, NULL, r.world_id, false, r.read_at
        FROM board_reads r JOIN boards b ON b.id = r.board_id
        ON CONFLICT (user_id, graph_id, item)
        DO UPDATE SET opened_at = GREATEST(user_recents.opened_at, EXCLUDED.opened_at)
    """)
    op.execute("""
        DELETE FROM user_recents r USING (
            SELECT user_id, graph_id, item, row_number() OVER (PARTITION BY user_id ORDER BY opened_at DESC) AS n
            FROM user_recents WHERE NOT pinned
        ) ranked
        WHERE r.user_id = ranked.user_id AND r.graph_id = ranked.graph_id AND r.item = ranked.item AND ranked.n > 50
    """)


def downgrade() -> None:
    pass
