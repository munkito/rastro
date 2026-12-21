"""F5: huella (SHA-256) de la definición confirmada en programaciones y triggers (hallazgos de
seguridad F2 y F16 del 21/12/2026: al editar una machine compartida, las programaciones y los
triggers de otros seguían con `confirmed` y corrían la versión nueva sin volver a confirmarla).

Las filas que ya existen quedan con `NULL`: el primer barrido adopta la huella de la definición
de ese momento (docs/api/F5.md §4 y §5).

Revision ID: 0014
Revises: 0013
"""

import sqlalchemy as sa
from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None

TABLES = ("machine_schedules", "graph_triggers")


def upgrade() -> None:
    for table in TABLES:
        op.add_column(table, sa.Column("definition_sha256", sa.String(64), nullable=True))


def downgrade() -> None:
    for table in TABLES:
        op.drop_column(table, "definition_sha256")
