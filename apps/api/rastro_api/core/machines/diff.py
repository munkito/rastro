"""Diff de las ejecuciones programadas (F5-19; F5-PLAN §1.7).

- Lo «producido» por una ejecución es su alcance S (todo lo que tocaron sus pasos, también lo
  que se fundió con una entidad que ya estaba) que sigue en el grafo, menos las entradas.
- Nuevas: lo producido ahora que no produjo la última ejecución terminada (`done`) de la misma
  programación. Desaparecidas: lo que aquella produjo y esta no.
- La primera ejecución es la línea base y no marca nada; también lo es la primera tras cambiar
  la machine o las entradas (`inputs_sha`).
- Se marcan con `watch_status` (`new` o `gone`) y `watch_seen_at` en un `update_entity` con
  autor `machine:<ref>`. Nunca se borra nada.
- Trabajo acotado (hallazgo F12 del 21/12/2026): una marca que no cabe en la entidad (pasaría de
  100 propiedades o de 64 KiB) se salta sin enviarla; un lote que falla quita la operación que
  señala el error (o se parte si no señala ninguna), y cada cierre hace como mucho
  `MAX_SUBMITS_PER_CLOSE` envíos. Lo que queda sin marcar se cuenta en `diff.unmarked`.
"""

import hashlib
import json
import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.graph.model import MAX_PROPERTIES, MAX_PROPERTIES_BYTES
from rastro_api.core.graph.ops import InvalidOps, OpIn, QuotaExceeded, submit_ops
from rastro_api.core.graph.typeinfo import CatalogLike
from rastro_api.db.graph_models import Entity
from rastro_api.db.machine_models import MachineRun, MachineRunEntity, MachineSchedule
from rastro_api.db.models import Graph
from rastro_api.logging_setup import log

OP_NS = uuid.UUID("0b6f5a4e-9d3c-4e1a-8c7b-2f1e6d5c4b3a")
OPS_PER_SUBMIT = 500
# Envíos de operaciones por cierre: 20.000 marcas (el alcance máximo, nuevas y desaparecidas)
# caben en 40 lotes; el resto es margen para reintentos. Decidido por Claude (F12, 21/12/2026).
MAX_SUBMITS_PER_CLOSE = 64


@dataclass
class Budget:
    """Envíos que le quedan a un cierre (o a un barrido, si se comparte)."""

    left: int = MAX_SUBMITS_PER_CLOSE
    used: int = 0

    def take(self) -> bool:
        if self.left <= 0:
            return False
        self.left -= 1
        self.used += 1
        return True


@dataclass(frozen=True)
class Diff:
    new: list[uuid.UUID]
    gone: list[uuid.UUID]
    produced: int
    baseline: bool

    def counts(self) -> dict[str, int]:
        return {"new": len(self.new), "gone": len(self.gone), "produced": self.produced}


def inputs_sha(ids: Iterable[uuid.UUID]) -> str:
    return hashlib.sha256(",".join(sorted(str(i) for i in ids)).encode()).hexdigest()


async def produced(db: AsyncSession, run: MachineRun, inputs: set[uuid.UUID]) -> set[uuid.UUID]:
    rows = await db.scalars(
        select(MachineRunEntity.entity_id)
        .join(Entity, Entity.id == MachineRunEntity.entity_id)
        .where(MachineRunEntity.run_id == run.id, Entity.graph_id == run.graph_id)
    )
    return set(rows.all()) - inputs


async def previous(db: AsyncSession, run: MachineRun) -> MachineRun | None:
    """La última ejecución terminada de la programación anterior a esta, ya con su diff."""
    found: MachineRun | None = await db.scalar(
        select(MachineRun)
        .where(
            MachineRun.schedule_id == run.schedule_id,
            MachineRun.status == "done",
            MachineRun.diff.is_not(None),
            MachineRun.id != run.id,
            MachineRun.created_at <= run.created_at,
        )
        .order_by(MachineRun.created_at.desc(), MachineRun.id.desc())
        .limit(1)
    )
    return found


async def compute(db: AsyncSession, run: MachineRun, sched: MachineSchedule) -> Diff:
    inputs = set(sched.input_entity_ids)
    now_ids = await produced(db, run, inputs)
    prev = await previous(db, run)
    sha = inputs_sha(inputs)
    if (
        prev is None
        or prev.machine_ref != run.machine_ref
        or (prev.diff or {}).get("inputs_sha") != sha
    ):
        return Diff([], [], len(now_ids), True)
    before = await produced(db, prev, inputs)
    return Diff(sorted(now_ids - before), sorted(before - now_ids), len(now_ids), False)


async def mark(
    db: AsyncSession,
    run: MachineRun,
    marks: dict[uuid.UUID, str],
    *,
    catalog: CatalogLike,
    at: datetime,
    budget: Budget | None = None,
) -> int:
    """Pone `watch_status` y `watch_seen_at` (sobre las propiedades actuales, con el grafo
    bloqueado) y devuelve cuántas marcó. Una entidad que no se puede actualizar se salta sin
    parar el resto."""
    if not marks:
        return 0
    budget = budget if budget is not None else Budget()
    await db.scalar(select(Graph.version).where(Graph.id == run.graph_id).with_for_update())
    rows = (
        await db.execute(
            select(Entity.id, Entity.properties).where(
                Entity.graph_id == run.graph_id, Entity.id.in_(list(marks))
            )
        )
    ).all()
    seen = at.isoformat().replace("+00:00", "Z")
    ops: list[OpIn] = []
    for eid, props in rows:
        new = {**dict(props or {}), "watch_status": marks[eid], "watch_seen_at": seen}
        if not _fits(new):  # se rechazaría: no se envía
            continue
        ops.append(
            OpIn(
                uuid.uuid5(OP_NS, f"{run.id}:{eid}"),
                "update_entity",
                {"id": str(eid), "set": {"properties": new}},
            )
        )
    done = 0
    for start in range(0, len(ops), OPS_PER_SUBMIT):
        done += await _submit(db, run, ops[start : start + OPS_PER_SUBMIT], catalog, budget)
    return done


def _fits(props: dict[str, Any]) -> bool:
    """Lo que comprueba `validate.check_properties` del tamaño, antes de enviar."""
    if len(props) > MAX_PROPERTIES:
        return False
    try:
        return len(json.dumps(props, ensure_ascii=False)) <= MAX_PROPERTIES_BYTES
    except (TypeError, ValueError):
        return False


def _culprit(exc: Exception, size: int) -> int | None:
    """La operación que señala el error (`loc = ["ops", i, ...]`), si la señala."""
    for err in getattr(exc, "errors", None) or []:
        loc = err.get("loc") or []
        if len(loc) > 1 and loc[0] == "ops" and isinstance(loc[1], int) and 0 <= loc[1] < size:
            return int(loc[1])
    return None


async def _submit(
    db: AsyncSession, run: MachineRun, ops: list[OpIn], catalog: CatalogLike, budget: Budget
) -> int:
    batches = [ops]
    applied = 0
    while batches:
        batch = batches.pop()
        if not budget.take():
            log.warning("schedule.mark_budget", run_id=str(run.id))
            return applied
        version = await db.scalar(select(Graph.version).where(Graph.id == run.graph_id))
        try:
            async with db.begin_nested():
                await submit_ops(
                    db, run.graph_id, int(version or 0), batch, catalog=catalog,
                    author=f"machine:{run.machine_ref}", author_kind="machine",
                )  # fmt: skip
            applied += len(batch)
        except (InvalidOps, QuotaExceeded) as exc:
            log.warning("schedule.mark_skipped", run_id=str(run.id), error=type(exc).__name__)
            if len(batch) == 1:  # esa entidad no admite la marca
                continue
            bad = _culprit(exc, len(batch))
            if bad is not None:  # se quita la que falla y se reintenta el resto
                batches.append(batch[:bad] + batch[bad + 1 :])
                continue
            half = len(batch) // 2
            batches += [batch[:half], batch[half:]]
    return applied


async def apply(
    db: AsyncSession, run: MachineRun, sched: MachineSchedule, *, catalog: CatalogLike,
    at: datetime, budget: Budget | None = None,
) -> Diff:  # fmt: skip
    """Calcula el diff, marca y lo guarda en la ejecución (`diff`)."""
    d = await compute(db, run, sched)
    marks = {e: "new" for e in d.new} | {e: "gone" for e in d.gone}
    done = await mark(db, run, marks, catalog=catalog, at=at, budget=budget)
    data: dict[str, Any] = {
        **d.counts(), "baseline": d.baseline, "inputs_sha": inputs_sha(sched.input_entity_ids),
        "unmarked": len(marks) - done,
    }  # fmt: skip
    run.diff = data
    return d
