"""Lectura del registro de operaciones para los triggers (F5-PLAN §1.6): entidades nuevas desde
un cursor, su profundidad y quién las creó.

- Nueva: un efecto `id_map` con `merged: false` de una operación `add_entities` (los `id_map` de
  `add_links` son enlaces).
- La ejecución que la creó sale de la propia operación: el `_provenance` que el worker pone en
  cada alta (`apply.py`). Sin él, la creó una persona, una importación o un agente.
- Profundidad: la `trigger_depth` de esa ejecución (la de su entrada + 1 si la lanzó un trigger;
  0 si no). Lo creado por una persona o una importación tiene profundidad 0.
"""

import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.db.graph_models import Entity, GraphOp
from rastro_api.db.transform_models import TransformRun
from rastro_sdk.machines import EntityView

PAGE = 20  # operaciones por página (una `add_entities` puede traer 5.000 elementos)
MAX_PAGES = 100  # por trigger y barrido (2.000 operaciones); lo que quede, en el siguiente
MAX_ITEMS_PER_PAGE = PAGE * 5000  # memoria máxima de una página, en elementos
MAX_FOUND = 20_000  # entidades nuevas por barrido; al llegar, para y el cursor queda ahí
CHUNK = 1000


@dataclass(frozen=True)
class NewEntity:
    entity_id: uuid.UUID
    run_id: uuid.UUID | None  # la ejecución de transform que la creó
    seq: int


@dataclass(frozen=True)
class Origin:
    depth: int
    trigger_ref: str | None


def _uuid(raw: Any) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(raw)) if raw else None
    except ValueError:
        return None


def created_entities(seq: int, payload: dict[str, Any], effects: list[Any]) -> list[NewEntity]:
    items = {i.get("tmp_id"): i for i in payload.get("entities") or [] if isinstance(i, dict)}
    out = []
    for fx in effects:
        if not isinstance(fx, dict) or fx.get("kind") != "id_map" or fx.get("merged"):
            continue
        eid = _uuid(fx.get("id"))
        if eid is None:
            continue
        prov = items.get(fx.get("tmp_id"), {}).get("_provenance") or []
        run_id = _uuid(prov[0].get("run_id")) if prov and isinstance(prov[0], dict) else None
        out.append(NewEntity(eid, run_id, seq))
    return out


async def head_seq(db: AsyncSession, graph_id: uuid.UUID) -> int:
    got = await db.scalar(select(func.max(GraphOp.seq)).where(GraphOp.graph_id == graph_id))
    return int(got or 0)


async def first_created_at(db: AsyncSession, graph_id: uuid.UUID, after: int) -> datetime | None:
    """Cuándo se escribió la primera operación pendiente (tras el cursor)."""
    got: datetime | None = await db.scalar(
        select(GraphOp.created_at)
        .where(GraphOp.graph_id == graph_id, GraphOp.seq > after)
        .order_by(GraphOp.seq)
        .limit(1)
    )
    return got


async def last_before(
    db: AsyncSession, graph_id: uuid.UUID, after: int, until: int, cutoff: datetime
) -> int | None:
    """El `seq` de la última operación pendiente anterior a `cutoff` (lo que se descarta)."""
    got = await db.scalar(
        select(func.max(GraphOp.seq)).where(
            GraphOp.graph_id == graph_id,
            GraphOp.seq > after,
            GraphOp.seq <= until,
            GraphOp.created_at < cutoff,
        )
    )
    return int(got) if got is not None else None


async def read_new(
    db: AsyncSession, graph_id: uuid.UUID, after: int, until: int
) -> tuple[list[NewEntity], int]:
    """Entidades nuevas de `(after, until]`, en páginas de `PAGE` operaciones `add_entities`
    (memoria acotada: solo una página a la vez). Para al pasar de `MAX_FOUND` entidades.
    Devuelve también hasta dónde leyó (el cursor nuevo)."""
    found: list[NewEntity] = []
    cursor = after
    for _ in range(MAX_PAGES):
        rows = (
            await db.execute(
                select(GraphOp.seq, GraphOp.payload, GraphOp.effects)
                .where(
                    GraphOp.graph_id == graph_id,
                    GraphOp.seq > cursor,
                    GraphOp.seq <= until,
                    GraphOp.type == "add_entities",
                )
                .order_by(GraphOp.seq)
                .limit(PAGE)
            )
        ).all()
        for seq, payload, effects in rows:
            found += created_entities(int(seq), payload or {}, effects or [])
        if len(rows) < PAGE:
            return found, until
        cursor = int(rows[-1][0])
        if len(found) >= MAX_FOUND:
            break
    return found, cursor


def _chunks(ids: Sequence[Any]) -> Iterable[Sequence[Any]]:
    for start in range(0, len(ids), CHUNK):
        yield ids[start : start + CHUNK]


async def origins(db: AsyncSession, run_ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, Origin]:
    ids = sorted(set(run_ids), key=str)
    out: dict[uuid.UUID, Origin] = {}
    for chunk in _chunks(ids):
        rows = await db.execute(
            select(TransformRun.id, TransformRun.trigger_depth, TransformRun.trigger_ref).where(
                TransformRun.id.in_(chunk)
            )
        )
        out.update({rid: Origin(int(d or 0), ref) for rid, d, ref in rows.all()})
    return out


async def entity_views(
    db: AsyncSession, graph_id: uuid.UUID, ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, EntityView]:
    """Lo que ve una expresión de las que siguen en el grafo (las borradas no están)."""
    out: dict[uuid.UUID, EntityView] = {}
    for chunk in _chunks(list(dict.fromkeys(ids))):
        rows = await db.execute(
            select(
                Entity.id, Entity.type_id, Entity.value, Entity.properties, Entity.bookmark
            ).where(Entity.graph_id == graph_id, Entity.id.in_(chunk))
        )
        out.update({i: EntityView(t, v, dict(p or {}), b) for i, t, v, p, b in rows.all()})
    return out
