"""F4b: informes generados en el worker (docs/F4b-PLAN.md §1.2)

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-19 21:00:00
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

STATUSES = ("queued", "running", "done", "error")


def upgrade() -> None:
    uuid_t = postgresql.UUID(as_uuid=True)
    ts = sa.DateTime(timezone=True)
    jsonb = postgresql.JSONB(astext_type=sa.Text())
    op.create_table(
        "report_jobs",
        sa.Column("id", uuid_t, primary_key=True),
        sa.Column(
            "graph_id", uuid_t, sa.ForeignKey("graphs.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("user_id", uuid_t, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("username", sa.String(64), nullable=False),
        sa.Column("format_id", sa.String(64), nullable=False),
        sa.Column("scope", sa.String(16), nullable=False),
        sa.Column("entity_ids", jsonb),
        sa.Column("lang", sa.String(5), nullable=False),
        sa.Column("classification", sa.String(16), nullable=False),
        sa.Column("image", sa.LargeBinary()),
        sa.Column("status", sa.Enum(*STATUSES, name="report_status"), nullable=False),
        sa.Column("progress", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("entities", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error", sa.String(500)),
        sa.Column("file", sa.LargeBinary()),
        sa.Column("size", sa.BigInteger()),
        sa.Column("sha256", sa.String(64)),
        sa.Column("info", jsonb, nullable=False, server_default="{}"),
        sa.Column("created_at", ts, server_default=sa.text("now()"), nullable=False),
        sa.Column("finished_at", ts),
        sa.Column("downloaded_at", ts),
    )
    op.create_index("ix_report_jobs_graph_id", "report_jobs", ["graph_id"])
    op.create_index("ix_report_jobs_user_id", "report_jobs", ["user_id"])
    op.create_index("ix_report_jobs_created_at", "report_jobs", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_report_jobs_created_at", table_name="report_jobs")
    op.drop_index("ix_report_jobs_user_id", table_name="report_jobs")
    op.drop_index("ix_report_jobs_graph_id", table_name="report_jobs")
    op.drop_table("report_jobs")
    sa.Enum(name="report_status").drop(op.get_bind(), checkfirst=True)
