"""f1 grafo: registro de operaciones, entidades, enlaces, historial y procedencia

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-17 20:00:00
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

JSONB = postgresql.JSONB(astext_type=sa.Text())
TS = sa.DateTime(timezone=True)


def _graph_fk() -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(["graph_id"], ["graphs.id"], ondelete="CASCADE")


def upgrade() -> None:
    op.create_table(
        "graph_ops",
        sa.Column("graph_id", sa.UUID(), nullable=False),
        sa.Column("seq", sa.BigInteger(), nullable=False),
        sa.Column("op_id", sa.UUID(), nullable=False),
        sa.Column("type", sa.String(length=32), nullable=False),
        sa.Column("payload", JSONB, nullable=False),
        sa.Column("effects", JSONB, nullable=False),
        sa.Column("author", sa.String(length=64), nullable=False),
        sa.Column("author_kind", sa.String(length=16), nullable=False),
        sa.Column("created_at", TS, server_default=sa.text("now()"), nullable=False),
        _graph_fk(),
        sa.PrimaryKeyConstraint("graph_id", "seq"),
        sa.UniqueConstraint("graph_id", "op_id", name="uq_graph_ops_op_id"),
    )
    op.create_table(
        "entities",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("graph_id", sa.UUID(), nullable=False),
        sa.Column("type_id", sa.String(length=100), nullable=False),
        sa.Column("value", sa.Text(), nullable=False),
        sa.Column("value_norm", sa.Text(), nullable=False),
        sa.Column("properties", JSONB, nullable=False),
        sa.Column("display_overrides", JSONB, nullable=False),
        sa.Column("weight", sa.SmallInteger(), nullable=False),
        sa.Column("bookmark", sa.String(length=10), nullable=True),
        sa.Column("note", sa.Text(), nullable=False),
        sa.Column("overlays", JSONB, nullable=False),
        sa.Column("pinned", sa.Boolean(), nullable=False),
        sa.Column("x", sa.Double(), nullable=False),
        sa.Column("y", sa.Double(), nullable=False),
        sa.Column("created_by", sa.String(length=64), nullable=False),
        sa.Column("created_at", TS, nullable=False),
        sa.Column("updated_at", TS, nullable=False),
        sa.Column("provenance", JSONB, nullable=False),
        _graph_fk(),
        sa.PrimaryKeyConstraint("id"),
    )
    # md5: un value_norm largo con caracteres multibyte no cabe en una entrada de btree.
    op.create_index("ix_entities_graph_norm", "entities", ["graph_id", sa.text("md5(value_norm)")])
    op.create_table(
        "links",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("graph_id", sa.UUID(), nullable=False),
        sa.Column("source_id", sa.UUID(), nullable=False),
        sa.Column("target_id", sa.UUID(), nullable=False),
        sa.Column("label", sa.String(length=200), nullable=False),
        sa.Column("properties", JSONB, nullable=False),
        sa.Column("direction", sa.String(length=10), nullable=False),
        sa.Column("style", sa.String(length=10), nullable=False),
        sa.Column("thickness", sa.SmallInteger(), nullable=False),
        sa.Column("color", sa.String(length=9), nullable=True),
        sa.Column("count", sa.Integer(), nullable=False),
        sa.Column("manual", sa.Boolean(), nullable=False),
        sa.Column("provenance", JSONB, nullable=False),
        _graph_fk(),
        sa.ForeignKeyConstraint(["source_id"], ["entities.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["target_id"], ["entities.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "graph_id",
            "source_id",
            "target_id",
            "label",
            name="uq_links_triple",
            deferrable=True,
            initially="DEFERRED",
        ),
    )
    op.create_index("ix_links_target", "links", ["target_id"])
    op.create_table(
        "entity_history",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("graph_id", sa.UUID(), nullable=False),
        sa.Column("entity_id", sa.UUID(), nullable=False),
        sa.Column("property", sa.String(length=64), nullable=False),
        sa.Column("old_value", JSONB, nullable=True),
        sa.Column("replaced_at", TS, nullable=False),
        sa.Column("op_id", sa.UUID(), nullable=False),
        _graph_fk(),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_entity_history_entity_id", "entity_history", ["entity_id"])
    op.create_table(
        "provenance",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("graph_id", sa.UUID(), nullable=False),
        sa.Column("subject_kind", sa.String(length=8), nullable=False),
        sa.Column("subject_id", sa.UUID(), nullable=False),
        sa.Column("transform_id", sa.String(length=200), nullable=False),
        sa.Column("transform_version", sa.String(length=50), nullable=False),
        sa.Column("run_id", sa.UUID(), nullable=True),
        sa.Column("input_entity_id", sa.UUID(), nullable=True),
        sa.Column("parameters", JSONB, nullable=False),
        sa.Column("executed_by", sa.String(length=64), nullable=False),
        sa.Column("executed_at", TS, nullable=False),
        sa.Column("source_name", sa.String(length=200), nullable=False),
        sa.Column("source_url", sa.Text(), nullable=True),
        sa.Column("raw_response_sha256", sa.String(length=64), nullable=True),
        sa.Column("raw_response_ref", sa.Text(), nullable=True),
        _graph_fk(),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_provenance_subject", "provenance", ["graph_id", "subject_id"])

    # Registro append-only (F1-09). Solo se pueden borrar filas en cascada al borrar su grafo
    # (o su caso): cuando el trigger se ejecuta, la fila del grafo ya no existe.
    op.execute(
        """
        CREATE FUNCTION graph_ops_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          IF TG_OP = 'DELETE' AND NOT EXISTS (SELECT 1 FROM graphs WHERE id = OLD.graph_id) THEN
            RETURN OLD;
          END IF;
          RAISE EXCEPTION 'graph_ops es append-only';
        END $$;
        """
    )
    op.execute(
        "CREATE TRIGGER graph_ops_no_update BEFORE UPDATE OR DELETE ON graph_ops "
        "FOR EACH ROW EXECUTE FUNCTION graph_ops_append_only()"
    )
    op.execute(
        "CREATE TRIGGER graph_ops_no_truncate BEFORE TRUNCATE ON graph_ops "
        "FOR EACH STATEMENT EXECUTE FUNCTION graph_ops_append_only()"
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS graph_ops_no_truncate ON graph_ops")
    op.execute("DROP TRIGGER IF EXISTS graph_ops_no_update ON graph_ops")
    op.execute("DROP FUNCTION IF EXISTS graph_ops_append_only()")
    op.drop_index("ix_provenance_subject", table_name="provenance")
    op.drop_table("provenance")
    op.drop_index("ix_entity_history_entity_id", table_name="entity_history")
    op.drop_table("entity_history")
    op.drop_index("ix_links_target", table_name="links")
    op.drop_table("links")
    op.drop_index("ix_entities_graph_norm", table_name="entities")
    op.drop_table("entities")
    op.drop_table("graph_ops")
