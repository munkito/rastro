"""f1 restore: índice de los estados anteriores registrados en graph_ops

`restore` solo recrea estados que el registro conoce (F1-09). Para encontrarlos sin recorrer todo
el registro del grafo, `graph_ops_restorable_ids(effects)` da los ids de los efectos con estado
anterior que se puede restaurar (`entity_delete`, `link_delete` y `link_upsert` con `before`), y un
índice GIN sobre esa expresión permite buscarlos con `&&`.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-17 23:00:00
"""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE FUNCTION graph_ops_restorable_ids(effects jsonb) RETURNS text[]
        LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE AS $$
          SELECT coalesce(array_agg(DISTINCT coalesce(fx->>'id', fx->'link'->>'id')), '{}')
          FROM pg_catalog.jsonb_array_elements(effects) AS fx
          WHERE pg_catalog.jsonb_typeof(fx->'before') = 'object'
            AND fx->>'kind' IN ('entity_delete', 'link_delete', 'link_upsert')
        $$
        """
    )
    op.execute(
        "CREATE INDEX ix_graph_ops_restorable ON graph_ops "
        "USING gin (graph_ops_restorable_ids(effects))"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_graph_ops_restorable")
    op.execute("DROP FUNCTION IF EXISTS graph_ops_restorable_ids(jsonb)")
