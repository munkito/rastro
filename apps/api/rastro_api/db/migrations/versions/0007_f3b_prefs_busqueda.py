"""F3b: preferencias por grafo y usuario (B2) e índice trigram para la búsqueda global (B3)

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-19 10:00:00
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "graph_prefs",
        sa.Column("graph_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("data", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["graph_id"], ["graphs.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("graph_id", "user_id"),
    )
    # La clave primaria empieza por graph_id; borrar un usuario necesita el índice por user_id.
    op.create_index("ix_graph_prefs_user_id", "graph_prefs", ["user_id"])
    # pg_trgm ya existe desde 0001.
    op.create_index(
        "ix_entities_value_norm_trgm",
        "entities",
        ["value_norm"],
        postgresql_using="gin",
        postgresql_ops={"value_norm": "gin_trgm_ops"},
    )


def downgrade() -> None:
    op.drop_index("ix_entities_value_norm_trgm", table_name="entities")
    op.drop_index("ix_graph_prefs_user_id", table_name="graph_prefs")
    op.drop_table("graph_prefs")
