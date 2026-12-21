"""Triggers del barrido (F5 · E5; F5-PLAN §1.6). `machine_tick` llama a `run(ctx)` en cada
barrido, con el cerrojo consultivo ya tomado.

- Lee el interruptor global en cada barrido (variable de entorno y `machine_settings`): apagado,
  no dispara nada ni mueve ningún cursor y lo apunta en Redis; al encenderse, cada trigger solo
  retoma la última hora y descarta lo anterior con aviso.
- Trabajo acotado por barrido (S5c): como mucho `SWEEP_BATCH` filas, en orden estable
  (grafo, machine) y con un cursor en Redis que retoma donde se quedó el barrido anterior y
  vuelve al principio al llegar al final; con las activaciones topadas por usuario y grafo
  (`caps.MAX_TRIGGERS_PER_*`), nadie acapara los barridos ni deja a otros sin turno.
- Cada fila activa de `graph_triggers` va en su propia transacción (`trigger_fire.fire`): una
  rota no para las demás. Los jobs se encolan tras confirmar.
"""

import uuid
from typing import Any

from sqlalchemy import select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.machines import scope, trigger_settings
from rastro_api.core.machines.registry import MachineRegistry
from rastro_api.core.machines.trigger_fire import FireDeps, fire, resume_cutoff
from rastro_api.core.transforms import queue
from rastro_api.core.transforms.remote import with_remotes
from rastro_api.db.base import get_engine
from rastro_api.db.machine_models import GraphTrigger
from rastro_api.logging_setup import log
from rastro_api.settings import get_settings

SWEEP_BATCH = 200  # Decidido por Claude; revisable
CURSOR_KEY = "trigger_sweep_cursor"


async def _batch(db: AsyncSession, redis: Any) -> tuple[list[tuple[uuid.UUID, str]], bool]:
    """Las siguientes `SWEEP_BATCH` filas activas tras el cursor; si no quedan, empieza de
    nuevo. Devuelve también si con esas filas se completa la vuelta."""
    raw = await redis.get(CURSOR_KEY)
    after: tuple[uuid.UUID, str] | None = None
    if raw:
        gid, _, ref = (raw.decode() if isinstance(raw, bytes) else raw).partition("|")
        try:
            after = (uuid.UUID(gid), ref)
        except ValueError:
            after = None
    for start in (after, None) if after else (None,):
        q = select(GraphTrigger.graph_id, GraphTrigger.machine_ref).where(
            GraphTrigger.enabled.is_(True)
        )
        if start is not None:
            q = q.where(tuple_(GraphTrigger.graph_id, GraphTrigger.machine_ref) > start)
        rows = (
            await db.execute(
                q.order_by(GraphTrigger.graph_id, GraphTrigger.machine_ref).limit(SWEEP_BATCH)
            )
        ).all()
        if rows:
            keys = [(g, r) for g, r in rows]
            last = keys[-1]
            if len(keys) < SWEEP_BATCH:  # fin de la vuelta: el siguiente barrido empieza de nuevo
                await redis.delete(CURSOR_KEY)
                return keys, True
            await redis.set(CURSOR_KEY, f"{last[0]}|{last[1]}", ex=3600)
            return keys, False
    await redis.delete(CURSOR_KEY)
    return [], True


def _machines(ctx: dict[str, Any]) -> MachineRegistry:
    reg = ctx.get("machines")
    if reg is None:
        reg = MachineRegistry(plugins_dir=get_settings().plugins_dir, runtime=ctx.get("catalog_rt"))
        ctx["machines"] = reg
    assert isinstance(reg, MachineRegistry)
    return reg


async def run(ctx: dict[str, Any]) -> None:
    redis = ctx["redis"]
    async with AsyncSession(get_engine()) as db:
        eff = trigger_settings.effective(await trigger_settings.load(db), get_settings())
        if not eff.triggers:
            await trigger_settings.mark_off(redis)
            return
        keys, lap_done = await _batch(db, redis)
    resumed = await trigger_settings.was_off(redis)
    cutoff = resume_cutoff(scope.now(), resumed)
    machines = _machines(ctx)
    for gid, ref in keys:
        async with AsyncSession(get_engine(), expire_on_commit=False) as db:
            deps = FireDeps(
                redis=redis, registry=await with_remotes(db, ctx["registry"]),
                catalog=ctx["catalog"], master=ctx["master"], machines=machines,
                per_hour=eff.per_hour, resume_cutoff=cutoff,
            )  # fmt: skip
            try:
                jobs = await fire(db, deps, gid, ref)
                await db.commit()
            except Exception as exc:  # una fila rota no para las demás
                await db.rollback()
                log.error("trigger.tick_failed", graph_id=str(gid), machine_ref=ref,
                          error=type(exc).__name__)  # fmt: skip
                continue
        if jobs:
            await queue.enqueue(redis, jobs)
    if resumed and lap_done:  # el aviso de «apagado» dura hasta cubrir todas las filas
        await trigger_settings.clear_off(redis)
