"""`GET /state`: el JSON lo construye PostgreSQL (50.000 entidades sin pasar por Python).

Dos formatos con los mismos datos (docs/api/F1.md §2):
- `objects` (por defecto): `{version, entities: Entity[], links: Link[]}`.
- `columns`: `{version, format, entity_fields, entities: [[…]], link_fields, links: [[…]]}`, cada
  fila con los valores en el orden de su lista de campos. Sin repetir los nombres en cada fila, el
  JSON pesa la mitad y PostgreSQL lo construye en la mitad de tiempo; es el que usa el cliente web.

Presupuesto (auditoría de seguridad, F8): PostgreSQL mide el JSON antes de enviarlo y, si pasa de
`STATE_MAX_BYTES`, no lo manda (413 `graph_too_large`); si cabe, lo entrega ya en bytes UTF-8, sin
la copia en `str` (que con un carácter fuera del plano básico ocupa 4 bytes por carácter).

Las consultas solo interpolan fragmentos fijos del código (nunca datos): por eso los `noqa: S608`.
"""

import uuid
from typing import Literal

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.graph.oplog import TS_SQL

StateFormat = Literal["objects", "columns"]

# Un grafo con el máximo de F1-01 (50.000 entidades y 100.000 enlaces) ocupa unos 65 MiB en
# `objects`. La API tiene 512 MiB: el presupuesto deja sitio a la copia del controlador. Cada
# `/state` reserva este tamaño del presupuesto común (`core/membudget.py`, F12).
STATE_MAX_BYTES = 128 * 1024 * 1024


class StateTooLarge(HTTPException):
    def __init__(self) -> None:
        super().__init__(413, "graph_too_large")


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

# Una sola sentencia: versión, entidades y enlaces salen de la misma instantánea. El JSON se
# construye una vez (`MATERIALIZED`) y solo viaja si cabe en el presupuesto.
_GUARD = """
WITH s AS MATERIALIZED ({body})
SELECT CASE WHEN octet_length(s.doc) <= :max THEN convert_to(s.doc, 'UTF8') END,
       octet_length(s.doc)
FROM s
"""

_BODY: dict[StateFormat, str] = {
    "objects": f"""
SELECT json_build_object('version', g.version,
  'entities', ({_agg(_object(_ENTITY_COLS), "entities", _ENT_ORDER)}),
  'links', ({_agg(_object(_LINK_COLS), "links", " ORDER BY id")}))::text AS doc
FROM graphs g WHERE g.id = :gid
""",  # noqa: S608
    "columns": f"""
SELECT json_build_object('version', g.version, 'format', 'columns',
  'entity_fields', {_quoted(ENTITY_FIELDS)},
  'entities', ({_agg(_array(_ENTITY_COLS), "entities", _ENT_ORDER)}),
  'link_fields', {_quoted(LINK_FIELDS)},
  'links', ({_agg(_array(_LINK_COLS), "links", "")}))::text AS doc
FROM graphs g WHERE g.id = :gid
""",  # noqa: S608
}
_STATE = {fmt: _GUARD.format(body=body) for fmt, body in _BODY.items()}


async def state_json(
    db: AsyncSession,
    graph_id: uuid.UUID,
    fmt: StateFormat = "objects",
    max_bytes: int | None = None,
) -> bytes | None:
    """El estado del grafo en JSON, en el formato pedido, o None si el grafo no existe.

    Lanza `StateTooLarge` (413) si el JSON ya construido, con su escapado, pasa de `max_bytes`
    (por defecto `STATE_MAX_BYTES`)."""
    # el tope se lee al llamar, no al definir: así lo puede cambiar la configuración o una prueba
    params = {"gid": graph_id, "max": STATE_MAX_BYTES if max_bytes is None else max_bytes}
    row = (await db.execute(text(_STATE[fmt]), params)).one_or_none()
    if row is None:
        return None
    if row[0] is None:
        raise StateTooLarge
    return bytes(row[0])
