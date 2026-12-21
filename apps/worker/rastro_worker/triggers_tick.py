"""Triggers del barrido (F5 · E5; F5-PLAN §1.6). `machine_tick` llama a `run(ctx)` en cada
barrido, con el cerrojo consultivo ya tomado.

- Lee el interruptor global en cada barrido (variable de entorno y `machine_settings`): apagado,
  no dispara nada ni mueve ningún cursor y lo apunta en Redis; al encenderse, cada trigger solo
  retoma la última hora y descarta lo anterior con aviso.
- Cada fila activa de `graph_triggers` va en su propia transacción (`trigger_fire.fire`): una
  rota no para las demás. Los jobs se encolan tras confirmar.
"""

import uuid
from typing import Any

from sqlalchemy import select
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
        keys: list[tuple[uuid.UUID, str]] = [
            (g, r)
            for g, r in (
                await db.execute(
                    select(GraphTrigger.graph_id, GraphTrigger.machine_ref)
                    .where(GraphTrigger.enabled.is_(True))
                    .order_by(GraphTrigger.updated_at)
                )
            ).all()
        ]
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
    if resumed:
        await trigger_settings.clear_off(redis)
