"""Programaciones del barrido (F5 · E6). `machine_tick` llama a `run(ctx)` en cada barrido, con
el cerrojo consultivo ya tomado.

1. Cierra las ejecuciones programadas que terminaron (`done` sin `diff`): diff, marcas y aviso.
   Cada cierre hace como mucho `diff.MAX_SUBMITS_PER_CLOSE` envíos de operaciones y el barrido
   deja de cerrar al gastar `TICK_SUBMITS` (las demás esperan al siguiente): un diff caro no
   retiene el barrido de todos (hallazgo F12 del 21/12/2026).
2. Si las programaciones están encendidas (variable y admin), dispara las vencidas
   (`next_run_at <= ahora`, `FOR UPDATE SKIP LOCKED`), cada una en su transacción.

El reloj se inyecta con `ctx["clock"]` (una función sin argumentos que da la hora UTC) o con
`now=`; todo lo demás va en UTC.
"""

import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.catalog.generation import CatalogChanged
from rastro_api.core.machines import diff, notify
from rastro_api.core.machines.events import enqueue_advance
from rastro_api.core.machines.registry import MachineRegistry
from rastro_api.core.machines.schedule import schedules_enabled
from rastro_api.core.machines.schedule_fire import Engines, close_run, fire
from rastro_api.core.packages.runtime import refresh_ctx
from rastro_api.db.base import get_engine
from rastro_api.db.machine_models import MachineRun, MachineSchedule
from rastro_api.logging_setup import log
from rastro_api.settings import get_settings

BATCH = 100
# Reparto entre dueños (S5c): de cada dueño entran como mucho 10 vencidas por barrido y las que
# reintentan (`retry_until`) van detrás de las nuevas del mismo dueño; los dueños se alternan
# por turno. Decidido por Claude; revisable.
PER_OWNER = 10
# Envíos de operaciones de los cierres de un barrido: al menos 4 cierres con su tope entero.
TICK_SUBMITS = 4 * diff.MAX_SUBMITS_PER_CLOSE


def clock(ctx: dict[str, Any]) -> datetime:
    fn: Callable[[], datetime] | None = ctx.get("clock")
    return fn() if fn is not None else datetime.now(UTC)


def engines(ctx: dict[str, Any]) -> Engines:
    machines = ctx.get("machines")
    if machines is None:
        machines = ctx["machines"] = MachineRegistry(
            plugins_dir=get_settings().plugins_dir, runtime=ctx.get("catalog_rt")
        )
    return Engines(machines, ctx["registry"], ctx["catalog"])


async def pending_ids(now: datetime) -> list[uuid.UUID]:
    """Las ejecuciones programadas terminadas que aún no tienen diff, las más antiguas antes."""
    async with AsyncSession(get_engine()) as db:
        return list(
            (
                await db.scalars(
                    select(MachineRun.id)
                    .where(
                        MachineRun.origin == "schedule",
                        MachineRun.status == "done",
                        MachineRun.diff.is_(None),
                        MachineRun.schedule_id.is_not(None),
                    )
                    .order_by(MachineRun.created_at)
                    .limit(BATCH)
                )
            ).all()
        )


async def close_finished(ctx: dict[str, Any], now: datetime) -> int:
    """Cierra las pendientes mientras quede presupuesto del barrido; devuelve cuántas miró."""
    spent = n = 0
    for rid in await pending_ids(now):
        if spent + diff.MAX_SUBMITS_PER_CLOSE > TICK_SUBMITS:
            break
        spent += await _close_one(ctx, rid, now)
        n += 1
    return n


async def _close_one(ctx: dict[str, Any], rid: uuid.UUID, now: datetime) -> int:
    """Cierra una; devuelve los envíos de operaciones que gastó."""
    budget = diff.Budget()
    async with AsyncSession(get_engine(), expire_on_commit=False) as db:
        try:
            run = await db.scalar(
                select(MachineRun)
                .where(MachineRun.id == rid, MachineRun.diff.is_(None))
                .with_for_update(skip_locked=True)
            )
            sched = (
                await db.get(MachineSchedule, run.schedule_id) if run and run.schedule_id else None
            )
            if run is None or sched is None:
                return budget.used
            out = await close_run(db, run, sched, catalog=ctx["catalog"], now=now, budget=budget)
            await db.commit()
        except Exception as exc:  # una ejecución rota no para el barrido
            await db.rollback()
            if isinstance(exc, CatalogChanged):
                await refresh_ctx(ctx, force=True)
            log.error("schedule.diff_failed", run_id=str(rid), error=type(exc).__name__)
            return budget.used
    await notify.enqueue(ctx["redis"], out)
    return budget.used


async def due_ids(db: AsyncSession, now: datetime) -> list[uuid.UUID]:
    """Vencidas de este barrido, repartidas por turnos entre dueños: la 1.ª de cada uno, luego
    la 2.ª... (dentro de cada dueño, las nuevas antes que las que reintentan, y por antigüedad)."""
    turn = (
        func.row_number()
        .over(
            partition_by=MachineSchedule.created_by,
            order_by=(MachineSchedule.retry_until.is_not(None), MachineSchedule.next_run_at),
        )
        .label("turn")
    )
    due = (
        select(MachineSchedule.id.label("id"), MachineSchedule.next_run_at.label("at"), turn)
        .where(MachineSchedule.enabled, MachineSchedule.next_run_at <= now)
        .subquery()
    )
    rows = await db.scalars(
        select(due.c.id).where(due.c.turn <= PER_OWNER).order_by(due.c.turn, due.c.at).limit(BATCH)
    )
    return list(rows.all())


async def fire_due(ctx: dict[str, Any], now: datetime) -> int:
    async with AsyncSession(get_engine()) as db:
        if not await schedules_enabled(db):
            return 0
        ids = await due_ids(db, now)
    for sid in ids:
        await _fire_one(ctx, sid, now)
    return len(ids)


async def _fire_one(ctx: dict[str, Any], sid: uuid.UUID, now: datetime) -> None:
    async with AsyncSession(get_engine(), expire_on_commit=False) as db:
        try:
            sched = await db.scalar(
                select(MachineSchedule)
                .where(
                    MachineSchedule.id == sid,
                    MachineSchedule.enabled,
                    MachineSchedule.next_run_at <= now,
                )
                .with_for_update(skip_locked=True)
            )
            if sched is None:
                return
            fired = await fire(db, sched, engines(ctx), now)
            await db.commit()
        except Exception as exc:
            await db.rollback()
            if isinstance(exc, CatalogChanged):
                await refresh_ctx(ctx, force=True)
            log.error("schedule.fire_failed", schedule_id=str(sid), error=type(exc).__name__)
            return
    if fired.run is not None:
        await enqueue_advance(ctx["redis"], fired.run.id, 0)
    await notify.enqueue(ctx["redis"], fired.deliveries)


async def run(ctx: dict[str, Any], *, now: datetime | None = None) -> None:
    now = now or clock(ctx)
    await refresh_ctx(ctx)
    await close_finished(ctx, now)
    await fire_due(ctx, now)
