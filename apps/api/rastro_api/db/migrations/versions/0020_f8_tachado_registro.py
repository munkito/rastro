"""F8 · purga (F8-03): tachado controlado del registro de operaciones.

`graph_ops` sigue siendo append-only (ni DELETE ni TRUNCATE; el borrado en cascada del grafo, como
antes). La única excepción es el tachado de la purga por retención:

- `graph_ops_redactions (graph_id, subject_id, redacted_at)` registra qué ids de entidad o enlace
  de un grafo se purgaron (solo ids y fecha: sirve de constancia);
- un UPDATE de `graph_ops` solo pasa si no cambia ninguna columna salvo `payload` y `effects`, y
  **el trigger no escribe lo que trae el UPDATE**: rehace las dos columnas desde la fila anterior
  con `graph_ops_redact_*`, que sustituyen valor, propiedades, nota, ajustes de presentación,
  overlays, etiqueta y procedencia de los ids registrados por `[redacted]`, `{}`, `""` o `[]` y
  marcan el estado con `"redacted": true`. Así, quien llegue a esta vía solo puede borrar datos de
  lo ya purgado, nunca escribir otros.

Revision ID: 0020
Revises: 0019
"""

import sqlalchemy as sa
from alembic import op

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None

MARK = "[redacted]"

_FUNCTIONS = f"""
CREATE FUNCTION graph_ops_redact_obj(o jsonb) RETURNS jsonb
LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
  SELECT CASE WHEN jsonb_typeof(o) = 'object' THEN (
    SELECT coalesce(jsonb_object_agg(k, CASE
        WHEN k IN ('value', 'value_norm', 'label') THEN to_jsonb('{MARK}'::text)
        WHEN k IN ('properties', 'display_overrides') THEN '{{}}'::jsonb
        WHEN k = 'note' THEN '""'::jsonb
        WHEN k IN ('overlays', 'provenance', '_provenance') THEN '[]'::jsonb
        ELSE v END), '{{}}'::jsonb)
    FROM jsonb_each(o) AS e(k, v)) || '{{"redacted": true}}'::jsonb
  ELSE o END
$$;

CREATE FUNCTION graph_ops_is_redacted(g uuid, rid text) RETURNS boolean
LANGUAGE sql STABLE PARALLEL SAFE AS $$
  SELECT rid IS NOT NULL AND EXISTS (
    SELECT 1 FROM graph_ops_redactions r WHERE r.graph_id = g AND r.subject_id = lower(rid))
$$;

-- efectos: el estado (`entity`/`link`) y el anterior (`before`) de cada id registrado
CREATE FUNCTION graph_ops_redact_effects(g uuid, effects jsonb) RETURNS jsonb
LANGUAGE sql STABLE PARALLEL SAFE AS $$
  SELECT coalesce(jsonb_agg(
    CASE
      WHEN fx->>'kind' IN ('entity_upsert', 'link_upsert', 'entity_delete', 'link_delete')
       AND graph_ops_is_redacted(g, coalesce(
             fx->'entity'->>'id', fx->'link'->>'id', fx->>'id', fx->'before'->>'id'))
      THEN fx
        || CASE WHEN fx ? 'entity' THEN
             jsonb_build_object('entity', graph_ops_redact_obj(fx->'entity')) ELSE '{{}}' END
        || CASE WHEN fx ? 'link' THEN
             jsonb_build_object('link', graph_ops_redact_obj(fx->'link')) ELSE '{{}}' END
        || CASE WHEN jsonb_typeof(fx->'before') = 'object' THEN
             jsonb_build_object('before', graph_ops_redact_obj(fx->'before')) ELSE '{{}}' END
      -- el `tmp_id` lo elige el cliente y puede llevar el valor
      WHEN fx->>'kind' = 'id_map' AND graph_ops_is_redacted(g, fx->>'id')
      THEN fx || jsonb_build_object('tmp_id', 'redacted:' || (fx->>'id'))
      ELSE fx END ORDER BY n), '[]'::jsonb)
  FROM jsonb_array_elements(effects) WITH ORDINALITY AS e(fx, n)
$$;

-- una referencia que no es un uuid es un `tmp_id` del cliente: puede llevar el valor
CREATE FUNCTION graph_ops_redact_ref(r jsonb) RETURNS jsonb
LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
  SELECT CASE WHEN jsonb_typeof(r) = 'string' AND (r #>> '{{}}') !~*
    '^[0-9a-f]{{8}}-[0-9a-f]{{4}}-[0-9a-f]{{4}}-[0-9a-f]{{4}}-[0-9a-f]{{12}}$'
    THEN to_jsonb('{MARK}'::text) ELSE r END
$$;

CREATE FUNCTION graph_ops_redact_item(it jsonb, rid text) RETURNS jsonb
LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
  SELECT graph_ops_redact_obj(it)
    || CASE WHEN it ? 'tmp_id' THEN jsonb_build_object('tmp_id', 'redacted:' || rid)
       ELSE '{{}}' END
    || CASE WHEN it ? 'source_id' THEN
         jsonb_build_object('source_id', graph_ops_redact_ref(it->'source_id')) ELSE '{{}}' END
    || CASE WHEN it ? 'target_id' THEN
         jsonb_build_object('target_id', graph_ops_redact_ref(it->'target_id')) ELSE '{{}}' END
$$;

-- el id real de cada elemento es el suyo (`restore`) o el del `id_map` de su `tmp_id`; el mapa se
-- construye una sola vez por operación y se une por hash (coste lineal, no un barrido por elemento)
CREATE FUNCTION graph_ops_redact_items(g uuid, items jsonb, effects jsonb) RETURNS jsonb
LANGUAGE sql STABLE PARALLEL SAFE AS $$
  SELECT coalesce(jsonb_agg(
    CASE WHEN q.rid IS NOT NULL AND graph_ops_is_redacted(g, q.rid)
      THEN graph_ops_redact_item(q.it, q.rid) ELSE q.it END
    ORDER BY q.n), '[]'::jsonb)
  FROM (
    SELECT e.it, e.n, coalesce(e.it->>'id', m.id) AS rid
    FROM jsonb_array_elements(items) WITH ORDINALITY AS e(it, n)
    LEFT JOIN (
      SELECT DISTINCT ON (fx->>'tmp_id') fx->>'tmp_id' AS tmp_id, fx->>'id' AS id
      FROM jsonb_array_elements(effects) AS fx
      WHERE fx->>'kind' = 'id_map'
      ORDER BY fx->>'tmp_id'
    ) m ON m.tmp_id = e.it->>'tmp_id'
  ) q
$$;

-- payload: altas y restauraciones por elemento; cambios (`set`) si tocan un id registrado
CREATE FUNCTION graph_ops_redact_payload(g uuid, kind text, payload jsonb, effects jsonb)
RETURNS jsonb LANGUAGE sql STABLE PARALLEL SAFE AS $$
  SELECT CASE
    WHEN kind IN ('add_entities', 'add_links', 'restore') THEN payload
      || CASE WHEN jsonb_typeof(payload->'entities') = 'array' THEN jsonb_build_object(
           'entities', graph_ops_redact_items(g, payload->'entities', effects)) ELSE '{{}}' END
      || CASE WHEN jsonb_typeof(payload->'links') = 'array' THEN jsonb_build_object(
           'links', graph_ops_redact_items(g, payload->'links', effects)) ELSE '{{}}' END
    WHEN kind IN ('update_entity', 'update_link') AND jsonb_typeof(payload->'set') = 'object'
     AND (graph_ops_is_redacted(g, payload->>'id') OR EXISTS (
           SELECT 1 FROM jsonb_array_elements(effects) AS fx
           WHERE graph_ops_is_redacted(g, coalesce(fx->'entity'->>'id', fx->'link'->>'id'))))
      THEN payload || jsonb_build_object(
        'set', graph_ops_redact_obj(payload->'set') - 'redacted',
        'id', graph_ops_redact_ref(payload->'id'))
    ELSE payload END
$$;

CREATE OR REPLACE FUNCTION graph_ops_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    IF NOT EXISTS (SELECT 1 FROM graphs WHERE id = OLD.graph_id) THEN
      RETURN OLD;
    END IF;
  ELSIF TG_OP = 'UPDATE' THEN
    -- solo el tachado de la purga (migración 0020): el contenido lo rehace el trigger
    IF NEW.graph_id = OLD.graph_id AND NEW.seq = OLD.seq AND NEW.op_id = OLD.op_id
       AND NEW.type = OLD.type AND NEW.author = OLD.author
       AND NEW.author_kind = OLD.author_kind AND NEW.created_at = OLD.created_at
       AND EXISTS (SELECT 1 FROM graph_ops_redactions WHERE graph_id = OLD.graph_id) THEN
      NEW.payload := graph_ops_redact_payload(OLD.graph_id, OLD.type, OLD.payload, OLD.effects);
      NEW.effects := graph_ops_redact_effects(OLD.graph_id, OLD.effects);
      RETURN NEW;
    END IF;
  END IF;
  RAISE EXCEPTION 'graph_ops es append-only';
END $$;
"""  # noqa: S608 (constante: solo la marca `MARK`)

_ORIGINAL = """
CREATE OR REPLACE FUNCTION graph_ops_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'DELETE' AND NOT EXISTS (SELECT 1 FROM graphs WHERE id = OLD.graph_id) THEN
    RETURN OLD;
  END IF;
  RAISE EXCEPTION 'graph_ops es append-only';
END $$;
"""


def upgrade() -> None:
    op.create_table(
        "graph_ops_redactions",
        sa.Column(
            "graph_id",
            sa.UUID(),
            sa.ForeignKey("graphs.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("subject_id", sa.String(length=36), primary_key=True),
        sa.Column(
            "redacted_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    for stmt in _FUNCTIONS.split("$$;\n")[:-1]:  # asyncpg: una sentencia por llamada
        op.execute(stmt + "$$")


def downgrade() -> None:
    op.execute(_ORIGINAL)
    for fn in (
        "graph_ops_redact_payload(uuid, text, jsonb, jsonb)",
        "graph_ops_redact_items(uuid, jsonb, jsonb)",
        "graph_ops_redact_item(jsonb, text)",
        "graph_ops_redact_ref(jsonb)",
        "graph_ops_redact_effects(uuid, jsonb)",
        "graph_ops_is_redacted(uuid, text)",
        "graph_ops_redact_obj(jsonb)",
    ):
        op.execute(f"DROP FUNCTION IF EXISTS {fn}")
    op.drop_table("graph_ops_redactions")
