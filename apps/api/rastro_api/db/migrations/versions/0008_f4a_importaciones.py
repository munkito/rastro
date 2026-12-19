"""F4a: importaciones en curso y plantillas de mapeo (docs/F4a-PLAN.md §1.2)

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-19 16:00:00
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

STATUSES = ("awaiting_mapping", "queued", "running", "done", "error", "cancelled")


def upgrade() -> None:
    uuid_t = postgresql.UUID(as_uuid=True)
    ts = sa.DateTime(timezone=True)
    jsonb = postgresql.JSONB(astext_type=sa.Text())
    op.create_table(
        "import_jobs",
        sa.Column("id", uuid_t, primary_key=True),
        sa.Column(
            "graph_id", uuid_t, sa.ForeignKey("graphs.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("user_id", uuid_t, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("username", sa.String(64), nullable=False),
        sa.Column("format_id", sa.String(64), nullable=False),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("size", sa.BigInteger(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("data", sa.LargeBinary()),
        sa.Column("status", sa.Enum(*STATUSES, name="import_status"), nullable=False),
        sa.Column("mapping", jsonb),
        sa.Column("options", jsonb, nullable=False, server_default="{}"),
        sa.Column("summary", jsonb, nullable=False, server_default="{}"),
        sa.Column("progress", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error", sa.String(500)),
        sa.Column("seq_from", sa.BigInteger()),
        sa.Column("seq_to", sa.BigInteger()),
        sa.Column("created_at", ts, server_default=sa.text("now()"), nullable=False),
        sa.Column("finished_at", ts),
    )
    op.create_index("ix_import_jobs_graph_id", "import_jobs", ["graph_id"])
    op.create_index("ix_import_jobs_created_at", "import_jobs", ["created_at"])
    op.create_index("ix_import_jobs_user_id", "import_jobs", ["user_id"])
    op.create_table(
        "import_templates",
        sa.Column("id", uuid_t, primary_key=True),
        sa.Column("user_id", uuid_t, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("columns", jsonb, nullable=False),
        sa.Column("mapping", jsonb, nullable=False),
        sa.Column("updated_at", ts, server_default=sa.text("now()"), nullable=False),
        sa.UniqueConstraint("user_id", "name", name="uq_import_templates_user_name"),
    )


def downgrade() -> None:
    op.drop_table("import_templates")
    op.drop_index("ix_import_jobs_user_id", table_name="import_jobs")
    op.drop_index("ix_import_jobs_created_at", table_name="import_jobs")
    op.drop_index("ix_import_jobs_graph_id", table_name="import_jobs")
    op.drop_table("import_jobs")
    sa.Enum(name="import_status").drop(op.get_bind(), checkfirst=True)
