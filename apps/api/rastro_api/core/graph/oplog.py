"""Registro de operaciones (`graph_ops`, append-only) y lecturas en JSON hechas por PostgreSQL."""

import uuid
from typing import Any, cast

from sqlalchemy import String, Table, Text, func, select, text
from sqlalchemy import cast as sql_cast
from sqlalchemy.dialects.postgresql import JSONB, insert
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.graph.model import parse_ts
from rastro_api.db.graph_models import EntityHistory, GraphOp

# Mismo formato que `model.ts`: las fechas salen iguales en `effects` y en las lecturas.
TS_SQL = """to_char({col} AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"+00:00"')"""

# Página de operaciones con tope de número (`:lim`) y de bytes (`:budget`, auditoría F11). La
# CTE recursiva recorre por `seq` y para en cuanto se pasa del presupuesto: no mide (ni serializa)
# más filas de las que entran. Siempre entra al menos una, aunque ella sola pase del presupuesto.
_OPS_SQL = f"""
WITH RECURSIVE pick AS (
  SELECT f.seq, octet_length(f.payload::text) + octet_length(f.effects::text) AS used, 1 AS n
  FROM (SELECT seq, payload, effects FROM graph_ops
        WHERE graph_id = :gid AND seq > :since ORDER BY seq LIMIT 1) f
  UNION ALL
  SELECT o.seq, p.used + octet_length(o.payload::text) + octet_length(o.effects::text), p.n + 1
  FROM pick p CROSS JOIN LATERAL (
    SELECT seq, payload, effects FROM graph_ops
    WHERE graph_id = :gid AND seq > p.seq ORDER BY seq LIMIT 1
  ) o
  WHERE p.used < :budget AND p.n < :lim
)
SELECT coalesce(json_agg(json_build_object(
    'seq', seq, 'op_id', op_id, 'type', type, 'payload', payload, 'effects', effects,
    'author', author, 'author_kind', author_kind, 'created_at', {TS_SQL.format(col="created_at")}
  ) ORDER BY seq), '[]')::text, count(*), max(seq),
  (SELECT version FROM graphs WHERE id = :gid)
FROM graph_ops WHERE graph_id = :gid AND seq IN (SELECT seq FROM pick)
"""  # noqa: S608

# Bytes de `payload` y `effects` por página de `GET /ops` (y del cuerpo de un 409).
OPS_PAGE_MAX_BYTES = 16 * 1024 * 1024


# Estados anteriores registrados: `before` de `entity_delete`, `link_delete` y de los `link_upsert`
# que cambiaron un enlace existente. `graph_ops_restorable_ids(effects)` (migración 0003) da los
# ids de esos efectos y tiene un índice GIN: solo se leen las operaciones que tocan esos ids.
# Solo los `RECORDS_PER_ID` más recientes de cada id y, entre todos, `RECORDS_MAX_BYTES` (escaneo
# de F8, F15): un enlace sumado miles de veces no se carga entero en la API.
_RANKED_SQL = """
WITH fx AS (
  SELECT CASE WHEN e.fx->>'kind' = 'entity_delete' THEN 'entity' ELSE 'link' END AS kind,
         coalesce(e.fx->>'id', e.fx->'link'->>'id') AS id,
         e.fx->'before' AS before, o.seq, e.n
  FROM graph_ops o CROSS JOIN LATERAL jsonb_array_elements(o.effects) WITH ORDINALITY AS e(fx, n)
  WHERE o.graph_id = :gid
    AND graph_ops_restorable_ids(o.effects) && CAST(:ids AS text[])
    AND jsonb_typeof(e.fx->'before') = 'object'
    AND e.fx->>'kind' IN ('entity_delete', 'link_delete', 'link_upsert')
    AND coalesce(e.fx->>'id', e.fx->'link'->>'id') = ANY(CAST(:ids AS text[]))
), ranked AS (
  SELECT fx.*, row_number() OVER (PARTITION BY kind, id ORDER BY seq DESC, n DESC) AS rk FROM fx
)
"""
# texto fijo, sin nada del usuario (los valores van como parámetros)
_SIZE_TAIL = "SELECT coalesce(sum(octet_length(before::text)), 0) FROM ranked WHERE rk <= :per_id"
_ROWS_TAIL = "SELECT kind, id, before FROM ranked WHERE rk <= :per_id ORDER BY seq, n"
_RECORDS_SIZE_SQL = _RANKED_SQL + _SIZE_TAIL
_RECORDS_SQL = _RANKED_SQL + _ROWS_TAIL
RECORDS_PER_ID = 50
RECORDS_MAX_BYTES = 64 * 1024 * 1024
# Reenviar `op_id` ya aplicados devuelve sus `effects`: con el mismo tope que los de una petición
# (`ops.EFFECTS_MAX_BYTES`) y holgura por la forma de medir (escaneo de F8, F10). Un reintento de
# una petición que se aplicó siempre cabe.
REPLAY_MAX_BYTES = 80 * 1024 * 1024


class RecordsTooLarge(Exception):
    """El historial que pide un `restore` pasa de `RECORDS_MAX_BYTES`."""


class ReplayTooLarge(Exception):
    """Los `effects` de los `op_id` reenviados pasan de `REPLAY_MAX_BYTES`."""


class OpIdTaken(Exception):
    """El `op_id` ya lo usó otra clase de autor (pista del escaneo de F8): machines y transforms
    derivan los suyos del id de la ejecución, que ve cualquier editor del caso."""

    def __init__(self, op_id: uuid.UUID) -> None:
        super().__init__(str(op_id))
        self.op_id = op_id


async def recorded_states(
    db: AsyncSession, graph_id: uuid.UUID, ids: list[str]
) -> list[tuple[str, str, dict[str, Any]]]:
    """(`entity` | `link`, id, estado) de los últimos estados anteriores registrados de esos ids,
    en orden. `RecordsTooLarge` si no caben en el presupuesto (se mide en PostgreSQL)."""
    if not ids:
        return []
    params = {"gid": graph_id, "ids": ids, "per_id": RECORDS_PER_ID}
    size = int(await db.scalar(text(_RECORDS_SIZE_SQL), params) or 0)
    if size > RECORDS_MAX_BYTES:
        raise RecordsTooLarge
    stmt = text(_RECORDS_SQL).columns(kind=String, id=String, before=JSONB)
    rows = (await db.execute(stmt, params)).all()
    return [(r.kind, r.id, r.before) for r in rows]


async def ops_json(
    db: AsyncSession, graph_id: uuid.UUID, since: int, limit: int
) -> tuple[str, int, bool]:
    """`CommittedOp[]` con `seq > since` ya en JSON (como mucho `limit` y unos
    `OPS_PAGE_MAX_BYTES`), la versión a la que llega quien las aplica y si quedan más.

    La versión es la del grafo o, si la página se cortó, el `seq` de la última. Todo sale de una
    sola sentencia, así que es coherente aunque otro escriba a la vez."""
    params = {"gid": graph_id, "since": since, "lim": limit, "budget": OPS_PAGE_MAX_BYTES}
    row = (await db.execute(text(_OPS_SQL), params)).one()
    body, count, last, version = str(row[0]), int(row[1]), row[2], int(row[3] or 0)
    if count and int(last) < version:
        return body, int(last), True
    return body, max(version, since), False


async def known_results(
    db: AsyncSession,
    graph_id: uuid.UUID,
    op_ids: list[uuid.UUID],
    author_kind: str | None = None,
) -> dict[str, dict[str, Any]]:
    """Resultado original de las operaciones ya aplicadas (idempotencia por `op_id`).

    `OpIdTaken` si alguna la aplicó otra clase de autor que `author_kind` (antes de medir ni
    leer sus `effects`); `ReplayTooLarge` si sus `effects` pasan de `REPLAY_MAX_BYTES` (se mide
    en PostgreSQL)."""
    where = (GraphOp.graph_id == graph_id, GraphOp.op_id.in_(op_ids))
    if author_kind is not None:
        stmt_kind = select(GraphOp.op_id).where(*where, GraphOp.author_kind != author_kind)
        if (taken := await db.scalar(stmt_kind.limit(1))) is not None:
            raise OpIdTaken(taken)
    used = func.coalesce(func.sum(func.octet_length(sql_cast(GraphOp.effects, Text))), 0)
    if int(await db.scalar(select(used).where(*where)) or 0) > REPLAY_MAX_BYTES:
        raise ReplayTooLarge
    stmt = select(GraphOp.op_id, GraphOp.seq, GraphOp.effects).where(*where)
    return {
        str(r.op_id): {"op_id": str(r.op_id), "seq": r.seq, "effects": r.effects}
        for r in (await db.execute(stmt)).all()
    }


async def foreign_since(
    db: AsyncSession, graph_id: uuid.UUID, since: int, op_ids: list[uuid.UUID]
) -> bool:
    """¿Hay operaciones posteriores a `since` que no estén en esta petición?"""
    stmt = (
        select(GraphOp.seq)
        .where(GraphOp.graph_id == graph_id, GraphOp.seq > since, GraphOp.op_id.not_in(op_ids))
        .limit(1)
    )
    return (await db.scalar(stmt)) is not None


async def append(db: AsyncSession, rows: list[dict[str, Any]]) -> None:
    if rows:
        await db.execute(insert(cast(Table, GraphOp.__table__)), rows)


async def append_history(
    db: AsyncSession,
    graph_id: uuid.UUID,
    now: str,
    items: list[tuple[uuid.UUID, str, str, Any]],
) -> None:
    """Valores `loose` sustituidos por una fusión: (op_id, entity_id, propiedad, valor)."""
    if not items:
        return
    at = parse_ts(now)
    rows = [
        {
            "graph_id": graph_id,
            "entity_id": uuid.UUID(eid),
            "property": prop,
            "old_value": old,
            "replaced_at": at,
            "op_id": op_id,
        }
        for op_id, eid, prop, old in items
    ]
    await db.execute(insert(cast(Table, EntityHistory.__table__)), rows)
