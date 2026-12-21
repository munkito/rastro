"""Lectura por tandas de las propiedades de entidades para las expresiones (auditoría 21/12, F2 y
F4): cada entidad puede llevar 64 KiB de JSON y un JSON hostil (`[[],[],...]`) ocupa en Python
unas 20 veces más. Las tandas se cortan por bytes (`octet_length` del texto JSON, medido en la
BD sin traerlo) y por filas; cada una se evalúa y se suelta antes de leer la siguiente.

Valores decididos por Claude; revisables."""

import uuid
from collections.abc import Iterable, Sequence
from typing import Any

from sqlalchemy import Text, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.db.graph_models import Entity
from rastro_sdk.machines import EntityView

BATCH_BYTES = 4 * 1024 * 1024  # JSON de propiedades por tanda (en memoria, ~20x en el peor caso)
BATCH_ROWS = 500  # entidades por tanda
STEP_MAX_BYTES = 128 * 1024 * 1024  # por paso `filter`/`select` con `where` (`props_too_large`)
SWEEP_MAX_BYTES = 128 * 1024 * 1024  # por barrido de un trigger (corta entre operaciones)
CHUNK = 1000  # ids por sentencia


class PropsTooLarge(Exception):
    """Las propiedades que tendría que leer un paso pasan de `STEP_MAX_BYTES`."""

    def __init__(self, total: int, limit: int) -> None:
        super().__init__(f"{total} bytes de propiedades (tope {limit})")
        self.total, self.limit = total, limit


def size_column() -> Any:
    """Bytes del JSON de `properties`, calculados en la BD."""
    return func.coalesce(func.octet_length(cast(Entity.properties, Text)), 0)


def plan(
    items: Iterable[tuple[uuid.UUID, int]],
    *,
    batch_bytes: int | None = None,
    batch_rows: int | None = None,
) -> list[list[uuid.UUID]]:
    """Parte `(id, bytes)` en tandas seguidas, en el mismo orden. Una entidad mayor que la tanda
    va sola."""
    max_bytes = BATCH_BYTES if batch_bytes is None else batch_bytes
    max_rows = BATCH_ROWS if batch_rows is None else batch_rows
    out: list[list[uuid.UUID]] = []
    cur: list[uuid.UUID] = []
    used = 0
    for eid, size in items:
        if cur and (used + size > max_bytes or len(cur) >= max_rows):
            out.append(cur)
            cur, used = [], 0
        cur.append(eid)
        used += size
    if cur:
        out.append(cur)
    return out


def _chunks(ids: Sequence[uuid.UUID]) -> Iterable[Sequence[uuid.UUID]]:
    for start in range(0, len(ids), CHUNK):
        yield ids[start : start + CHUNK]


async def sizes(
    db: AsyncSession, graph_id: uuid.UUID, ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, int]:
    """Bytes de propiedades de las que siguen en el grafo (sin traer las propiedades)."""
    out: dict[uuid.UUID, int] = {}
    for chunk in _chunks(list(dict.fromkeys(ids))):
        rows = await db.execute(
            select(Entity.id, size_column()).where(
                Entity.graph_id == graph_id, Entity.id.in_(chunk)
            )
        )
        out.update({i: int(s) for i, s in rows.all()})
    return out


async def load(
    db: AsyncSession, graph_id: uuid.UUID, ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, EntityView]:
    """Lo que ve una expresión de una tanda (las borradas no están)."""
    out: dict[uuid.UUID, EntityView] = {}
    for chunk in _chunks(list(dict.fromkeys(ids))):
        rows = await db.execute(
            select(
                Entity.id, Entity.type_id, Entity.value, Entity.properties, Entity.bookmark
            ).where(Entity.graph_id == graph_id, Entity.id.in_(chunk))
        )
        out.update({i: EntityView(t, v, dict(p or {}), b) for i, t, v, p, b in rows.all()})
    return out
