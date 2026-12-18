"""F2: aceptación del disclaimer de un transform, una vez por usuario y texto (PROMPT §6.1)

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-18 08:00:00
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "disclaimer_acceptances",
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("transform_id", sa.String(length=200), nullable=False),
        sa.Column("text_sha256", sa.String(length=64), nullable=False),
        sa.Column(
            "accepted_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("user_id", "transform_id", "text_sha256"),
    )


def downgrade() -> None:
    op.drop_table("disclaimer_acceptances")
