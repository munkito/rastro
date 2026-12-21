"""Barrido de las ejecuciones de machine (F5 · E4): cron de arq cada `machine_tick_seconds`.

Con un cerrojo consultivo de sesión (`pg_try_advisory_lock`): si otro barrido sigue en marcha,
este no hace nada. Por cada ejecución activa aplica `Tick` (plazo de 24 h, preguntas caducadas,
avances perdidos, esperas cumplidas y `waiting_capacity`) y después llama a los ganchos de E5
(`triggers_tick`) y E6 (`schedule_tick`), y el de F7 (`agent_tick`, solicitudes del agente).
"""

from typing import Any

from arq.cron import CronJob, cron
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.machines.advance import flush
from rastro_api.core.machines.control import tick_run
from rastro_api.core.machines.state import ACTIVE
from rastro_api.db.base import get_engine
from rastro_api.db.machine_models import MachineRun
from rastro_api.logging_setup import log
from rastro_worker import agent_tick, schedule_tick, triggers_tick
from rastro_worker.machines import deps_for

LOCK = "machine_tick"
TICK_TAG = "t"  # otro id de job que el de `finish()`: no chocan en la deduplicación de arq


async def sweep(ctx: dict[str, Any]) -> int:
    """Aplica `Tick` a cada ejecución activa. Devuelve cuántas miró."""
    async with AsyncSession(get_engine()) as db:
        ids = list(
            (await db.scalars(select(MachineRun.id).where(MachineRun.status.in_(ACTIVE)))).all()
        )
    for rid in ids:
        async with AsyncSession(get_engine(), expire_on_commit=False) as db:
            deps = await deps_for(ctx, db)
            try:
                await tick_run(db, rid, deps)
                await db.commit()
            except Exception as exc:  # una ejecución rota no para el barrido de las demás
                await db.rollback()
                log.error("machine.tick_failed", run_id=str(rid), error=type(exc).__name__)
                continue
        await flush(deps.out, rid, ctx["redis"], tag=TICK_TAG)
    return len(ids)


async def machine_tick(ctx: dict[str, Any]) -> int:
    async with get_engine().connect() as conn:
        key = {"k": LOCK}
        got = await conn.scalar(text("SELECT pg_try_advisory_lock(hashtextextended(:k, 0))"), key)
        await conn.commit()
        if not got:
            return -1
        try:
            n = await sweep(ctx)
            await triggers_tick.run(ctx)
            await schedule_tick.run(ctx)
            await agent_tick.run(ctx)
            return n
        finally:
            await conn.execute(text("SELECT pg_advisory_unlock(hashtextextended(:k, 0))"), key)
            await conn.commit()


def cron_job(seconds: float) -> CronJob:
    """Cada `seconds` (en segundos exactos de cada minuto si es menos de 60; si no, en minutos)."""
    step = max(1, int(seconds))
    if step < 60:
        return cron(machine_tick, second=set(range(0, 60, step)), unique=True, run_at_startup=True)
    minutes = max(1, step // 60)
    return cron(machine_tick, minute=set(range(0, 60, minutes)), second=0, run_at_startup=True)
