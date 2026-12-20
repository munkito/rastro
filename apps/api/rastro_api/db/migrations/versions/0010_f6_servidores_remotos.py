"""F6 · E3: servidores de transforms remotos (docs/api/remotos.md)

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-20 12:00:00
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    ts = sa.DateTime(timezone=True)
    op.create_table(
        "remote_servers",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("name", sa.String(32), nullable=False, unique=True),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("url", sa.String(2048), nullable=False),
        sa.Column("token_enc", sa.Text(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("manifest", postgresql.JSONB(astext_type=sa.Text())),
        sa.Column("manifest_read_at", ts),
        sa.Column("manifest_error", sa.Text()),
        sa.Column(
            "created_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
        ),
        sa.Column("created_at", ts, server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("kind IN ('rastro', 'trx')", name="ck_remote_servers_kind"),
        sa.CheckConstraint("name ~ '^[a-z0-9_]{1,32}$'", name="ck_remote_servers_name"),
    )
    op.create_index("ix_remote_servers_created_by", "remote_servers", ["created_by"])


def downgrade() -> None:
    op.drop_index("ix_remote_servers_created_by", table_name="remote_servers")
    op.drop_table("remote_servers")
