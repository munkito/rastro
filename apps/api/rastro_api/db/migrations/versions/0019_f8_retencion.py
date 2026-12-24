"""F8 · E2 (F8-02 y F8-03): retención y purga. `cases.purged_at` (marca de purgado),
`case_retention_notices` (avisos ya enviados, uno por etapa y fecha) y `transform_cache.case_id`
(para purgar la caché de un caso; las filas anteriores quedan sin caso y caducan solas).

Revision ID: 0019
Revises: 0018
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None

TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.add_column("cases", sa.Column("purged_at", TS, nullable=True))
    op.create_table(
        "case_retention_notices",
        sa.Column(
            "case_id",
            UUID(as_uuid=True),
            sa.ForeignKey("cases.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("stage", sa.Integer(), primary_key=True),
        sa.Column("retention_until", sa.Date(), primary_key=True),
        sa.Column("sent_at", TS, server_default=sa.func.now(), nullable=False),
    )
    op.add_column(
        "transform_cache",
        sa.Column(
            "case_id",
            UUID(as_uuid=True),
            sa.ForeignKey("cases.id", ondelete="CASCADE"),
            nullable=True,
        ),
    )
    op.create_index("ix_transform_cache_case_id", "transform_cache", ["case_id"])


def downgrade() -> None:
    op.drop_index("ix_transform_cache_case_id", table_name="transform_cache")
    op.drop_column("transform_cache", "case_id")
    op.drop_table("case_retention_notices")
    op.drop_column("cases", "purged_at")
