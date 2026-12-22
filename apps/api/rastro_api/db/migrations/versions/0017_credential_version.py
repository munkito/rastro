"""Versión de credenciales (`users.credential_version`, `agent_tokens.credential_version`):
hallazgos F3 y F4 del escaneo CLAUDE-SECURITY-20261222-003033. Cambiar la contraseña, activar o
quitar el MFA, cambiar el rol o desactivar al usuario la suben en la misma transacción; una
sesión o un token con otra versión ya no vale (docs/api/F0.md, docs/api/F7.md §1.4).

Revision ID: 0017
Revises: 0016
"""

import sqlalchemy as sa
from alembic import op

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for table in ("users", "agent_tokens"):
        op.add_column(
            table,
            sa.Column(
                "credential_version", sa.Integer(), server_default=sa.text("0"), nullable=False
            ),
        )


def downgrade() -> None:
    for table in ("agent_tokens", "users"):
        op.drop_column(table, "credential_version")
