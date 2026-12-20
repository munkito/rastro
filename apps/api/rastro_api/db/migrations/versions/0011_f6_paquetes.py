"""F6 · E5: paquetes instalables (ficheros en la BD) y generación del catálogo

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-20 18:00:00
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    ts = sa.DateTime(timezone=True)
    op.create_table(
        "installed_packages",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("version", sa.String(64), nullable=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("signer", sa.String(64)),
        sa.Column("source", sa.String(8), nullable=False),
        sa.Column("source_url", sa.String(2048)),
        sa.Column("terms_sha256", sa.String(64)),
        sa.Column("manifest", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("type_ids", postgresql.ARRAY(sa.String(100)), nullable=False),
        sa.Column(
            "installed_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
        ),
        sa.Column("installed_at", ts, server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("source IN ('upload', 'url')", name="ck_installed_packages_source"),
        sa.CheckConstraint("id ~ '^[a-z][a-z0-9_]{0,31}$'", name="ck_installed_packages_id"),
    )
    op.create_index("ix_installed_packages_installed_by", "installed_packages", ["installed_by"])
    op.create_table(
        "installed_package_files",
        sa.Column(
            "package_id",
            sa.String(32),
            sa.ForeignKey("installed_packages.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("path", sa.String(255), primary_key=True),
        sa.Column("data", sa.LargeBinary(), nullable=False),
    )
    op.create_table(
        "catalog_state",
        sa.Column("id", sa.SmallInteger(), primary_key=True),
        sa.Column("generation", sa.BigInteger(), nullable=False),
        sa.CheckConstraint("id = 1", name="ck_catalog_state_single"),
    )
    op.execute("INSERT INTO catalog_state (id, generation) VALUES (1, 0)")
    op.add_column(
        "remote_servers",
        sa.Column(
            "package_id",
            sa.String(32),
            sa.ForeignKey(
                "installed_packages.id",
                ondelete="CASCADE",
                name="remote_servers_package_id_fkey",
            ),
        ),
    )
    op.create_index("ix_remote_servers_package_id", "remote_servers", ["package_id"])


def downgrade() -> None:
    op.drop_index("ix_remote_servers_package_id", table_name="remote_servers")
    op.drop_constraint("remote_servers_package_id_fkey", "remote_servers", type_="foreignkey")
    op.drop_column("remote_servers", "package_id")
    op.drop_table("catalog_state")
    op.drop_table("installed_package_files")
    op.drop_index("ix_installed_packages_installed_by", table_name="installed_packages")
    op.drop_table("installed_packages")
