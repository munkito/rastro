"""F2: transforms, ejecuciones, caché, claves de API, evidencias y activación de paquetes

Ver docs/F2-PLAN.md. `cases.keep_evidence` (desactivado por defecto) decide si se guardan las
respuestas en bruto; el SHA-256 va siempre en la procedencia.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-18 07:22:37.634983
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "packages",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "transform_cache",
        sa.Column("key", sa.String(length=64), nullable=False),
        sa.Column("transform_id", sa.String(length=200), nullable=False),
        sa.Column("results", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("key"),
    )
    op.create_index(
        "ix_transform_cache_expires_at", "transform_cache", ["expires_at"], unique=False
    )
    op.create_table(
        "transform_settings",
        sa.Column("transform_id", sa.String(length=200), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("settings", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("cache_ttl", sa.Integer(), nullable=True),
        sa.Column("timeout", sa.Integer(), nullable=True),
        sa.Column("user_daily_quota", sa.Integer(), nullable=True),
        sa.Column("user_monthly_quota", sa.Integer(), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("transform_id"),
    )
    op.create_table(
        "api_keys",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("source_id", sa.String(length=64), nullable=False),
        sa.Column("owner_user_id", sa.UUID(), nullable=True),
        sa.Column("ciphertext", sa.Text(), nullable=False),
        sa.Column("daily_quota", sa.Integer(), nullable=True),
        sa.Column("monthly_quota", sa.Integer(), nullable=True),
        sa.Column("created_by", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
        ),
        sa.ForeignKeyConstraint(["owner_user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_api_keys_created_by", "api_keys", ["created_by"], unique=False)
    op.create_index("ix_api_keys_owner_user_id", "api_keys", ["owner_user_id"], unique=False)
    op.create_index(
        "uq_api_keys_org",
        "api_keys",
        ["source_id"],
        unique=True,
        postgresql_where=sa.text("owner_user_id IS NULL"),
    )
    op.create_index(
        "uq_api_keys_user",
        "api_keys",
        ["source_id", "owner_user_id"],
        unique=True,
        postgresql_where=sa.text("owner_user_id IS NOT NULL"),
    )
    op.create_table(
        "evidence",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("graph_id", sa.UUID(), nullable=False),
        sa.Column("run_id", sa.UUID(), nullable=True),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("body_gz", sa.LargeBinary(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["graph_id"], ["graphs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_evidence_graph_id", "evidence", ["graph_id"], unique=False)
    op.create_table(
        "transform_runs",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("graph_id", sa.UUID(), nullable=False),
        sa.Column("case_id", sa.UUID(), nullable=False),
        sa.Column("transform_id", sa.String(length=200), nullable=False),
        sa.Column("transform_version", sa.String(length=50), nullable=False),
        sa.Column("settings", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("limit", sa.Integer(), nullable=False),
        sa.Column(
            "status",
            sa.Enum("queued", "running", "done", "error", "cancelled", name="run_status"),
            nullable=False,
        ),
        sa.Column("total", sa.Integer(), nullable=False),
        sa.Column("finished", sa.Integer(), nullable=False),
        sa.Column("failed", sa.Integer(), nullable=False),
        sa.Column("created_by", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["case_id"], ["cases.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
        ),
        sa.ForeignKeyConstraint(["graph_id"], ["graphs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_transform_runs_case_id", "transform_runs", ["case_id"], unique=False)
    op.create_index("ix_transform_runs_created_by", "transform_runs", ["created_by"], unique=False)
    op.create_index("ix_transform_runs_graph_id", "transform_runs", ["graph_id"], unique=False)
    op.create_table(
        "transform_jobs",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("run_id", sa.UUID(), nullable=False),
        sa.Column("input_entity_id", sa.UUID(), nullable=False),
        sa.Column(
            "status",
            sa.Enum("queued", "running", "done", "error", "cancelled", name="run_status"),
            nullable=False,
        ),
        sa.Column("cached", sa.Boolean(), nullable=False),
        sa.Column("results", sa.Integer(), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["run_id"], ["transform_runs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_transform_jobs_run_id", "transform_jobs", ["run_id"], unique=False)
    op.add_column(
        "cases", sa.Column("keep_evidence", sa.Boolean(), server_default="false", nullable=False)
    )


def downgrade() -> None:
    op.drop_column("cases", "keep_evidence")
    op.drop_index("ix_transform_jobs_run_id", table_name="transform_jobs")
    op.drop_table("transform_jobs")
    op.drop_index("ix_transform_runs_graph_id", table_name="transform_runs")
    op.drop_index("ix_transform_runs_created_by", table_name="transform_runs")
    op.drop_index("ix_transform_runs_case_id", table_name="transform_runs")
    op.drop_table("transform_runs")
    op.drop_index("ix_evidence_graph_id", table_name="evidence")
    op.drop_table("evidence")
    op.drop_index(
        "uq_api_keys_user",
        table_name="api_keys",
        postgresql_where=sa.text("owner_user_id IS NOT NULL"),
    )
    op.drop_index(
        "uq_api_keys_org", table_name="api_keys", postgresql_where=sa.text("owner_user_id IS NULL")
    )
    op.drop_index("ix_api_keys_owner_user_id", table_name="api_keys")
    op.drop_index("ix_api_keys_created_by", table_name="api_keys")
    op.drop_table("api_keys")
    op.drop_table("transform_settings")
    op.drop_index("ix_transform_cache_expires_at", table_name="transform_cache")
    op.drop_table("transform_cache")
    op.drop_table("packages")
    sa.Enum(name="run_status").drop(op.get_bind(), checkfirst=True)
