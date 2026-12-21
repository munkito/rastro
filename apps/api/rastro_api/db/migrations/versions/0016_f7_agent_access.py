"""F7: interruptor por caso del acceso del agente, `cases.agent_access` (pregunta Q2 de
F7-PLAN §6): **desactivado por defecto**, también en los casos
que ya existen; solo el dueño del caso lo enciende.

Revision ID: 0016
Revises: 0015
"""

import sqlalchemy as sa
from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "cases",
        sa.Column("agent_access", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("cases", "agent_access")
