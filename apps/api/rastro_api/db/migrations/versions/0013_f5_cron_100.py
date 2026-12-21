"""F5: `machine_schedules.cron` admite 100 caracteres, como la API (hallazgo de las pruebas
adversariales de E6: un cron válido de 65-100 caracteres daba 500 al insertarlo).

Revision ID: 0013
Revises: 0012
"""

import sqlalchemy as sa
from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column(
        "machine_schedules", "cron", type_=sa.String(100), existing_type=sa.String(64),
        existing_nullable=False,
    )  # fmt: skip


def downgrade() -> None:
    op.execute("UPDATE machine_schedules SET cron = left(cron, 64) WHERE length(cron) > 64")
    op.alter_column(
        "machine_schedules", "cron", type_=sa.String(64), existing_type=sa.String(100),
        existing_nullable=False,
    )  # fmt: skip
