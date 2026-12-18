"""índices de las claves foráneas sin índice propio

Sin un índice que empiece por la columna de la clave foránea, borrar la fila padre obliga a recorrer
la tabla hija entera por cada fila. Al verificar F1, borrar un caso con un grafo de 50.000 entidades
y 100.000 enlaces tardaba unos 150 s (la cascada de `links.source_id`) y bloqueaba la lista de
casos mientras tanto.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-18 06:00:00
"""

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

INDEXES = [
    ("ix_links_source", "links", "source_id"),
    ("ix_entity_history_graph_id", "entity_history", "graph_id"),
    ("ix_case_members_user_id", "case_members", "user_id"),
    ("ix_cases_created_by", "cases", "created_by"),
]


def upgrade() -> None:
    for name, table, column in INDEXES:
        op.create_index(name, table, [column])


def downgrade() -> None:
    for name, table, _ in reversed(INDEXES):
        op.drop_index(name, table_name=table)
