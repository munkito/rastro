"""`GET /state`: el JSON lo construye PostgreSQL (50.000 entidades sin pasar por Python).

Dos formatos con los mismos datos (docs/api/F1.md §2):
- `objects` (por defecto): `{version, entities: Entity[], links: Link[]}`.
- `columns`: `{version, format, entity_fields, entities: [[…]], link_fields, links: [[…]]}`, cada
  fila con los valores en el orden de su lista de campos. Sin repetir los nombres en cada fila, el
  JSON pesa la mitad y PostgreSQL lo construye en la mitad de tiempo; es el que usa el cliente web.

Las consultas solo interpolan fragmentos fijos del código (nunca datos): por eso los `noqa: S608`.
"""

import uuid
from typing import Literal

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.graph.oplog import TS_SQL

StateFormat = Literal["objects", "columns"]

# (campo, expresión SQL), en el orden del contrato.
_ENTITY_COLS: list[tuple[str, str]] = [
    *((c, c) for c in ("id", "type_id", "value", "value_norm", "properties", "display_overrides")),
    *((c, c) for c in ("weight", "bookmark", "note", "overlays", "pinned", "x", "y", "created_by")),
    ("created_at", TS_SQL.format(col="created_at")),
    ("updated_at", TS_SQL.format(col="updated_at")),
    ("provenance", "provenance"),
]
_LINK_COLS: list[tuple[str, str]] = [
    (c, c)
    for c in (
        *("id", "source_id", "target_id", "label", "properties", "direction", "style"),
        *("thickness", "color", "count", "manual", "provenance"),
    )
]
ENTITY_FIELDS = [name for name, _ in _ENTITY_COLS]
LINK_FIELDS = [name for name, _ in _LINK_COLS]


def _object(cols: list[tuple[str, str]]) -> str:
    return "json_build_object(" + ", ".join(f"'{n}', {e}" for n, e in cols) + ")"


def _array(cols: list[tuple[str, str]]) -> str:
    return "json_build_array(" + ", ".join(e for _, e in cols) + ")"


def _agg(row: str, table: str, order: str) -> str:
    # solo fragmentos fijos de este módulo
    return f"SELECT coalesce(json_agg({row}{order}), '[]') FROM {table} WHERE graph_id = g.id"  # noqa: S608


def _quoted(names: list[str]) -> str:
    return "json_build_array(" + ", ".join(f"'{n}'" for n in names) + ")"


# Entidades por fecha de alta (el orden de la lista). En `columns` los enlaces no se ordenan: el
# cliente los guarda por id, y ordenar 100.000 filas anchas cuesta ≈ 0,5 s.
_ENT_ORDER = " ORDER BY created_at, id"

# Una sola sentencia: versión, entidades y enlaces salen de la misma instantánea.
_STATE: dict[StateFormat, str] = {
    "objects": f"""
SELECT json_build_object('version', g.version,
  'entities', ({_agg(_object(_ENTITY_COLS), "entities", _ENT_ORDER)}),
  'links', ({_agg(_object(_LINK_COLS), "links", " ORDER BY id")}))::text
FROM graphs g WHERE g.id = :gid
""",  # noqa: S608
    "columns": f"""
SELECT json_build_object('version', g.version, 'format', 'columns',
  'entity_fields', {_quoted(ENTITY_FIELDS)},
  'entities', ({_agg(_array(_ENTITY_COLS), "entities", _ENT_ORDER)}),
  'link_fields', {_quoted(LINK_FIELDS)},
  'links', ({_agg(_array(_LINK_COLS), "links", "")}))::text
FROM graphs g WHERE g.id = :gid
""",  # noqa: S608
}


async def state_json(
    db: AsyncSession, graph_id: uuid.UUID, fmt: StateFormat = "objects"
) -> bytes | None:
    """El estado del grafo en JSON, en el formato pedido, o None si el grafo no existe."""
    row = (await db.execute(text(_STATE[fmt]), {"gid": graph_id})).scalar_one_or_none()
    return row.encode() if row is not None else None
