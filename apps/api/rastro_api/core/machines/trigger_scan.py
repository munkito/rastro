"""Lectura del registro de operaciones para los triggers (F5-PLAN §1.6): entidades nuevas desde
un cursor, su profundidad y quién las creó.

- Nueva: un efecto `id_map` con `merged: false` de una operación `add_entities` (los `id_map` de
  `add_links` son enlaces).
- La ejecución que la creó sale de la propia operación: el `_provenance` que el worker pone en
  cada alta (`apply.py`). Sin él, la creó una persona, una importación o un agente.
- Las operaciones con `author_kind = agent` (MCP `add_entities`) no cuentan: ninguna entrada
  elegida por el agente dispara un trigger sin que una persona apruebe esa solicitud (auditoría
  22/12, F10). El cursor avanza igualmente. Lo que crea un transform lanzado desde una solicitud
  aprobada es `author_kind = transform`: es salida de una ejecución aprobada y sigue contando.
- Profundidad: la `trigger_depth` de esa ejecución (la de su entrada + 1 si la lanzó un trigger;
  0 si no). Lo creado por una persona o una importación tiene profundidad 0.
"""

import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.machines import view_batches
from rastro_api.db.graph_models import GraphOp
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
    """Regla de referencia en Python (la lectura usa `_NEW_SQL`, que hace lo mismo en la BD)."""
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


# Solo lo que hace falta de cada operación, sacado en la BD (auditoría 21/12, F4): ni `payload`
# ni `effects` enteros llegan a Python (una página podía ser 20 x 10 MiB de JSON). Misma regla que
# `created_entities`, que queda como referencia y las pruebas comparan con esta.
_NEW_SQL = text("""
WITH ops AS (
  SELECT seq, payload, effects FROM graph_ops
  WHERE graph_id = :gid AND seq = ANY(CAST(:seqs AS bigint[]))
),
fx AS (
  SELECT ops.seq, f.n, f.v->>'id' AS id, f.v->>'tmp_id' AS tmp
  FROM ops CROSS JOIN LATERAL jsonb_array_elements(
    CASE jsonb_typeof(ops.effects) WHEN 'array' THEN ops.effects ELSE '[]'::jsonb END
  ) WITH ORDINALITY AS f(v, n)
  WHERE jsonb_typeof(f.v) = 'object' AND f.v->>'kind' = 'id_map'
    AND coalesce(f.v->'merged', 'false'::jsonb) IN ('false'::jsonb, 'null'::jsonb)
),
pv AS (
  SELECT DISTINCT ON (ops.seq, e.v->>'tmp_id') ops.seq, e.v->>'tmp_id' AS tmp,
    CASE WHEN jsonb_typeof(e.v->'_provenance'->0) = 'object'
         THEN e.v->'_provenance'->0->>'run_id' END AS run_id
  FROM ops CROSS JOIN LATERAL jsonb_array_elements(
    CASE jsonb_typeof(ops.payload->'entities') WHEN 'array' THEN ops.payload->'entities'
    ELSE '[]'::jsonb END
  ) WITH ORDINALITY AS e(v, n)
  WHERE jsonb_typeof(e.v) = 'object'
  ORDER BY ops.seq, e.v->>'tmp_id', e.n DESC
)
SELECT fx.seq, fx.id, pv.run_id FROM fx
LEFT JOIN pv ON pv.seq = fx.seq AND pv.tmp = fx.tmp
ORDER BY fx.seq, fx.n
""")


async def _page(db: AsyncSession, graph_id: uuid.UUID, seqs: list[int]) -> list[NewEntity]:
    rows = (await db.execute(_NEW_SQL, {"gid": graph_id, "seqs": seqs})).all()
    out = []
    for seq, raw_id, raw_run in rows:
        eid = _uuid(raw_id)
        if eid is not None:
            out.append(NewEntity(eid, _uuid(raw_run), int(seq)))
    return out


async def read_new(
    db: AsyncSession, graph_id: uuid.UUID, after: int, until: int
) -> tuple[list[NewEntity], int]:
    """Entidades nuevas de `(after, until]`, en páginas de `PAGE` operaciones `add_entities`
    (memoria acotada: solo ids de una página a la vez). Para al pasar de `MAX_FOUND` entidades.
    Devuelve también hasta dónde leyó (el cursor nuevo)."""
    found: list[NewEntity] = []
    cursor = after
    for _ in range(MAX_PAGES):
        seqs = [
            int(r[0])
            for r in (
                await db.execute(
                    select(GraphOp.seq)
                    .where(
                        GraphOp.graph_id == graph_id,
                        GraphOp.seq > cursor,
                        GraphOp.seq <= until,
                        GraphOp.type == "add_entities",
                        GraphOp.author_kind != "agent",  # F10: lo del agente no dispara
                    )
                    .order_by(GraphOp.seq)
                    .limit(PAGE)
                )
            ).all()
        ]
        if seqs:
            found += await _page(db, graph_id, seqs)
        if len(seqs) < PAGE:
            return found, until
        cursor = seqs[-1]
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


async def view_sizes(
    db: AsyncSession, graph_id: uuid.UUID, ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, int]:
    return await view_batches.sizes(db, graph_id, ids)


async def entity_views(
    db: AsyncSession, graph_id: uuid.UUID, ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, EntityView]:
    """Lo que ve una expresión de las que siguen en el grafo (las borradas no están)."""
    return await view_batches.load(db, graph_id, ids)


class PropsBudgetExhausted(Exception):
    """Leer la tanda siguiente pasaría del tope de bytes del barrido."""


class ViewWindow:
    """Vistas de las entidades nuevas por tandas acotadas en bytes, en su orden; cada tanda se
    suelta al pasar a la siguiente (auditoría 21/12, F4). `get(..., unlimited=True)` lee aunque
    pase del tope (la primera operación de un barrido, para que siempre haya avance)."""

    def __init__(self, db: AsyncSession, graph_id: uuid.UUID, max_bytes: int) -> None:
        self.db, self.graph_id, self.max_bytes = db, graph_id, max_bytes
        self.batches: list[list[uuid.UUID]] = []
        self.cost: list[int] = []
        self.where: dict[uuid.UUID, int] = {}
        self.current = -1
        self.views: dict[uuid.UUID, EntityView] = {}
        self.spent = 0

    async def prepare(self, ids: Sequence[uuid.UUID]) -> None:
        sizes = await view_sizes(self.db, self.graph_id, ids)
        items = [(i, sizes[i]) for i in dict.fromkeys(ids) if i in sizes]
        self.batches = view_batches.plan(items)
        self.cost = [sum(sizes[i] for i in b) for b in self.batches]
        self.where = {i: k for k, b in enumerate(self.batches) for i in b}

    async def get(self, eid: uuid.UUID, *, unlimited: bool) -> EntityView | None:
        k = self.where.get(eid)
        if k is None:
            return None  # borrada
        if k != self.current:
            if self.spent + self.cost[k] > self.max_bytes and not unlimited:
                raise PropsBudgetExhausted
            self.views = {}
            self.views = await entity_views(self.db, self.graph_id, self.batches[k])
            self.current, self.spent = k, self.spent + self.cost[k]
        return self.views.get(eid)
