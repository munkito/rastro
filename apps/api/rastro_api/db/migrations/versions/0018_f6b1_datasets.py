"""F6b-1: conjuntos de datos (`datasets`, `dataset_records`, `dataset_names` y
`dataset_partitions`), atribución en la procedencia (`provenance.attribution`) y error de cuota
por fuente en los jobs (`transform_jobs.error_code` y `retry_after`). F6b-1-PLAN D2, D5 y D6,
ADR 0015, SYSTEM_DESIGN.md §3.

Revision ID: 0018
Revises: 0017
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY, JSONB

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None

TS = sa.DateTime(timezone=True)
EMPTY_JSON = sa.text("'{}'::jsonb")


def _dataset_fk(primary_key: bool = False) -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(
        "dataset_id",
        sa.String(65),
        sa.ForeignKey("datasets.id", ondelete="CASCADE"),
        nullable=False,
        primary_key=primary_key,
    )


def upgrade() -> None:
    # pg_trgm ya existe desde 0001.
    op.create_table(
        "datasets",
        sa.Column("id", sa.String(65), primary_key=True),
        sa.Column("package_id", sa.String(32), nullable=False),
        sa.Column("enabled", sa.Boolean()),
        sa.Column("settings", JSONB, server_default=EMPTY_JSON, nullable=False),
        sa.Column("generation", sa.BigInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column("generation_at", TS),
        sa.Column("status", sa.String(16), server_default=sa.text("'idle'"), nullable=False),
        sa.Column("started_at", TS),
        sa.Column("records", sa.BigInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column("last_success_at", TS),
        sa.Column("last_error", sa.String(1000)),
        sa.Column("last_error_at", TS),
        sa.Column("etag", sa.String(512)),
        sa.Column("last_modified", sa.String(128)),
        sa.Column("next_refresh_at", TS),
        sa.Column("updated_at", TS, server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("status IN ('idle', 'running', 'failed')", name="ck_datasets_status"),
        sa.CheckConstraint(
            "id ~ '^[a-z][a-z0-9_]{0,31}\\.[a-z][a-z0-9_]{0,31}$'", name="ck_datasets_id"
        ),
    )
    op.create_index("ix_datasets_next_refresh_at", "datasets", ["next_refresh_at"])

    op.create_table(
        "dataset_records",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        _dataset_fk(),
        sa.Column("generation", sa.BigInteger(), nullable=False),
        sa.Column("partition", sa.String(10), server_default=sa.text("''"), nullable=False),
        sa.Column("key", sa.String(256), nullable=False),
        sa.Column("name", sa.String(512), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("aliases", ARRAY(sa.String(512)), server_default=sa.text("'{}'"), nullable=False),
        sa.Column("data", JSONB, server_default=EMPTY_JSON, nullable=False),
        # el índice único empieza por dataset_id: sirve también de índice de la FK
        sa.UniqueConstraint(
            "dataset_id", "generation", "partition", "key", name="uq_dataset_records_key"
        ),
        sa.CheckConstraint(
            "kind IN ('person', 'organization', 'other')", name="ck_dataset_records_kind"
        ),
    )

    op.create_table(
        "dataset_names",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column(
            "record_id",
            sa.BigInteger(),
            sa.ForeignKey("dataset_records.id", ondelete="CASCADE"),
            nullable=False,
        ),
        _dataset_fk(),
        sa.Column("generation", sa.BigInteger(), nullable=False),
        sa.Column("name_norm", sa.Text(), nullable=False),
    )
    op.create_index("ix_dataset_names_record_id", "dataset_names", ["record_id"])
    op.create_index(
        "ix_dataset_names_dataset_generation", "dataset_names", ["dataset_id", "generation"]
    )
    op.create_index(
        "ix_dataset_names_trgm",
        "dataset_names",
        ["name_norm"],
        postgresql_using="gin",
        postgresql_ops={"name_norm": "gin_trgm_ops"},
    )

    op.create_table(
        "dataset_partitions",
        _dataset_fk(primary_key=True),
        sa.Column("partition", sa.String(10), primary_key=True),
        sa.Column("status", sa.String(16), server_default=sa.text("'pending'"), nullable=False),
        sa.Column("records", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("fetched_at", TS),
        sa.Column("error", sa.String(1000)),
        sa.CheckConstraint(
            "status IN ('pending', 'running', 'ok', 'empty', 'failed')",
            name="ck_dataset_partitions_status",
        ),
    )

    op.add_column("provenance", sa.Column("attribution", sa.String(500)))
    op.add_column("transform_jobs", sa.Column("error_code", sa.String(32)))
    op.add_column("transform_jobs", sa.Column("retry_after", sa.Integer()))


def downgrade() -> None:
    op.drop_column("transform_jobs", "retry_after")
    op.drop_column("transform_jobs", "error_code")
    op.drop_column("provenance", "attribution")
    op.drop_table("dataset_partitions")
    op.drop_index("ix_dataset_names_trgm", table_name="dataset_names")
    op.drop_table("dataset_names")
    op.drop_table("dataset_records")
    op.drop_table("datasets")
