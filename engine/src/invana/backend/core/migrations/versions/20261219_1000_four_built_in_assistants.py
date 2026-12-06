"""Four built-in assistants, skills, and sessions on no Graph.

``agents`` gains ``builtin_key`` (``explore`` · ``model`` · ``access`` · ``agents``, unique per person) and ``skills``
(the skills it is offered the tools of) and loses ``builtin``. Every agent keeps what it was offered: the skills
``graph.read``, ``boards``, ``model.propose`` and ``files``. A person's Assistant becomes **Explore**, keeping its
instructions, LLM, limits, job and sessions, and **Model**, **Access** and **Agents** are made beside it with
**Metadata only** as their job; an own agent already holding one of the four names is renamed ``<name> 2``.

``assistant_sessions.graph_id`` becomes nullable (Access's and Agents' sessions are on no Graph), and ``source``
(``conversation`` · ``run_it`` · ``mcp``) takes the place of ``run_it``.

Revision ID: 4b7e2c9a1d63
Revises: 695d21b52b0b
Created: 2026-12-19 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "4b7e2c9a1d63"
down_revision: str | None = "695d21b52b0b"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SOURCE = postgresql.ENUM("conversation", "run_it", "mcp", name="assistant_session_source")
EVERY_SKILL = ["graph.read", "boards", "model.propose", "files"]  # what every agent was offered before skills
MADE = [  # the built-ins made beside Explore: key, name, skills
    ("model", "Model", ["graph.read", "model.propose", "files"]),
    ("access", "Access", ["access.read", "graph.read"]),
    ("agents", "Agents", ["agents.read", "access.read", "graph.read"]),
]
NAMES = ["Explore", *(name for _, name, _ in MADE)]


def _free_names(bind: sa.Connection) -> None:
    """Rename each own agent holding a built-in's name, of a person with an Assistant, to ``<name> 2`` (or the next
    free number)."""
    holding = bind.execute(
        sa.text(
            "SELECT a.id, a.user_id, a.name FROM agents a WHERE NOT a.builtin AND a.name = ANY(:names) "
            "AND EXISTS (SELECT 1 FROM agents b WHERE b.user_id = a.user_id AND b.builtin)"
        ),
        {"names": NAMES},
    ).all()
    for agent_id, user_id, name in holding:
        taken = set(bind.scalars(sa.text("SELECT name FROM agents WHERE user_id = :u"), {"u": user_id}))
        free = next(f"{name} {n}" for n in range(2, len(taken) + 3) if f"{name} {n}" not in taken)
        bind.execute(sa.text("UPDATE agents SET name = :name WHERE id = :id"), {"name": free, "id": agent_id})


def upgrade() -> None:
    bind = op.get_bind()
    op.add_column("agents", sa.Column("builtin_key", sa.Text(), nullable=True))
    op.add_column(
        "agents", sa.Column("skills", postgresql.ARRAY(sa.Text()), server_default=sa.text("'{}'"), nullable=False)
    )
    bind.execute(sa.text("UPDATE agents SET skills = :skills"), {"skills": EVERY_SKILL})
    _free_names(bind)
    op.execute("UPDATE agents SET builtin_key = 'explore', name = 'Explore' WHERE builtin")
    for key, name, skills in MADE:
        bind.execute(
            sa.text(
                "INSERT INTO agents (id, user_id, name, builtin, builtin_key, skills, instructions) "
                "SELECT gen_random_uuid(), a.user_id, :name, false, :key, :skills, '' FROM agents a WHERE a.builtin"
            ),
            {"name": name, "key": key, "skills": skills},
        )
    op.execute(
        'INSERT INTO policy_attachments (id, policy_id, agent_id, "as") '
        "SELECT gen_random_uuid(), p.id, a.id, 'job' FROM agents a, access_policies p "
        "WHERE p.builtin AND a.builtin_key IN ('model', 'access', 'agents')"
    )
    op.drop_index("uq_agents_user_id_builtin", table_name="agents", postgresql_where=sa.text("builtin"))
    op.drop_column("agents", "builtin")
    op.create_index(
        "uq_agents_user_id_builtin_key",
        "agents",
        ["user_id", "builtin_key"],
        unique=True,
        postgresql_where=sa.text("builtin_key IS NOT NULL"),
    )

    SOURCE.create(bind, checkfirst=True)
    op.add_column("assistant_sessions", sa.Column("source", SOURCE, server_default="conversation", nullable=False))
    op.execute("UPDATE assistant_sessions SET source = 'run_it' WHERE run_it")
    op.drop_column("assistant_sessions", "run_it")
    op.alter_column("assistant_sessions", "graph_id", existing_type=sa.Uuid(), nullable=True)


def downgrade() -> None:
    op.execute("DELETE FROM assistant_sessions WHERE graph_id IS NULL")
    op.alter_column("assistant_sessions", "graph_id", existing_type=sa.Uuid(), nullable=False)
    op.add_column("assistant_sessions", sa.Column("run_it", sa.Boolean(), server_default="false", nullable=False))
    op.execute("UPDATE assistant_sessions SET run_it = source = 'run_it'")
    op.drop_column("assistant_sessions", "source")
    SOURCE.drop(op.get_bind(), checkfirst=True)

    op.drop_index(
        "uq_agents_user_id_builtin_key", table_name="agents", postgresql_where=sa.text("builtin_key IS NOT NULL")
    )
    op.add_column("agents", sa.Column("builtin", sa.Boolean(), server_default="false", nullable=False))
    op.execute("DELETE FROM agents WHERE builtin_key IN ('model', 'access', 'agents')")
    op.execute("UPDATE agents SET builtin = true, name = 'Assistant' WHERE builtin_key = 'explore'")
    op.alter_column("agents", "builtin", server_default=None)
    op.create_index(
        "uq_agents_user_id_builtin", "agents", ["user_id"], unique=True, postgresql_where=sa.text("builtin")
    )
    op.drop_column("agents", "skills")
    op.drop_column("agents", "builtin_key")
