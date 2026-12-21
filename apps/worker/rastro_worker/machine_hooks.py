"""Lo que hace un job de transform cuando su ejecución es de una machine (F5 · E4).

Va aparte para que `execute.py` no crezca:
- al aplicar, apunta en `machine_run_entities` lo que tocó y si lo creó (`record_applied`, en la
  misma transacción que la aplicación);
- tras confirmar, publica `ops_hint` en el canal de la machine;
- al cerrar la ejecución hija, encola `advance_machine` (`on_run_finished`). El id del job lleva
  la ejecución hija: si dos hijas acaban a la vez, ninguna se pierde por la deduplicación de arq.
"""

import uuid
from datetime import datetime

from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.machines import scope
from rastro_api.core.machines.events import enqueue_advance, publish
from rastro_api.core.transforms.apply import Applied
from rastro_api.db.machine_models import MachineRun
from rastro_api.db.transform_models import TransformRun


async def record_applied(
    db: AsyncSession,
    machine_run_id: uuid.UUID | None,
    machine_step: int | None,
    applied: Applied | None,
) -> None:
    """Recibe los valores ya leídos: tras aplicar, la fila del run puede estar caducada."""
    if machine_run_id is None or applied is None:
        return
    step = machine_step or 0
    await scope.record(db, machine_run_id, step, applied.entity_ids, applied.created_ids)


async def ops_hint(
    redis: Redis, machine_run_id: uuid.UUID | None, graph_id: uuid.UUID, applied: Applied | None
) -> None:
    if machine_run_id is None or applied is None:
        return
    event = {"type": "ops_hint", "graph_id": str(graph_id), "version": applied.outcome.version}
    await publish(redis, machine_run_id, event)


async def on_run_finished(db: AsyncSession, redis: Redis, run_id: uuid.UUID) -> None:
    row = (
        await db.execute(
            select(TransformRun.machine_run_id, TransformRun.machine_step).where(
                TransformRun.id == run_id
            )
        )
    ).one_or_none()
    if row is None or row.machine_run_id is None:
        return
    await enqueue_advance(redis, row.machine_run_id, row.machine_step or 0, f":{run_id.hex}")


async def cache_not_before(db: AsyncSession, machine_run_id: uuid.UUID | None) -> datetime | None:
    """Desde cuándo vale la caché para un job de esta machine (programadas, F5-19)."""
    if machine_run_id is None:
        return None
    found: datetime | None = await db.scalar(
        select(MachineRun.cache_not_before).where(MachineRun.id == machine_run_id)
    )
    return found
