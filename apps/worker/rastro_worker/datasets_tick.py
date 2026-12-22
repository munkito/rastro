"""Barrido de los conjuntos de datos (F6b-1 D2, ADR 0015): cron de arq cada 5 min.

Con un cerrojo consultivo (`pg_try_advisory_lock`), crea las filas de los conjuntos nuevos y
encola `refresh_dataset` de los encendidos (paquete activo e interruptor propio) y vencidos
(`next_refresh_at` pasado o nunca descargados). Con `RASTRO_DATASETS=off` no hace nada.
"""

from datetime import UTC, datetime
from typing import Any

from arq.cron import CronJob, cron
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.datasets.admin import job_id
from rastro_api.core.datasets.registry import DatasetRegistry
from rastro_api.core.datasets.state import off_reason
from rastro_api.db.base import get_engine
from rastro_api.db.dataset_models import Dataset
from rastro_api.settings import get_settings

LOCK = "datasets_tick"
EVERY_MINUTES = 5


async def due(registry: DatasetRegistry, now: datetime) -> list[str]:
    """Los conjuntos encendidos que toca actualizar."""
    async with AsyncSession(get_engine()) as db:
        await registry.sync_rows(db)
        await db.commit()
        on = await registry.package_enabled(db)
        rows = {r.id: r for r in (await db.scalars(select(Dataset))).all()}
    out = []
    for entry in registry:
        row = rows.get(entry.id)
        if off_reason(entry, row, package_on=on[entry.spec.package], datasets_on=True):
            continue
        if row is not None and row.status == "running":
            continue
        if row is None or row.next_refresh_at is None or row.next_refresh_at <= now:
            out.append(entry.id)
    return out


async def datasets_tick(ctx: dict[str, Any]) -> int:
    """Cuántas actualizaciones encoló (-1: apagado con RASTRO_DATASETS=off u otro barrido)."""
    if not get_settings().datasets_enabled:
        return -1
    registry: DatasetRegistry | None = ctx.get("datasets")
    if registry is None or not len(registry):
        return 0
    async with get_engine().connect() as conn:
        key = {"k": LOCK}
        got = await conn.scalar(text("SELECT pg_try_advisory_lock(hashtextextended(:k, 0))"), key)
        await conn.commit()
        if not got:
            return -1
        try:
            queued = 0
            for dataset_id in await due(registry, datetime.now(UTC)):
                job = await ctx["redis"].enqueue_job(
                    "refresh_dataset", dataset_id, False, _job_id=job_id(dataset_id)
                )
                queued += job is not None
            return queued
        finally:
            await conn.execute(text("SELECT pg_advisory_unlock(hashtextextended(:k, 0))"), key)


def cron_job() -> CronJob:
    return cron(
        datasets_tick,
        minute=set(range(0, 60, EVERY_MINUTES)),
        second=30,  # lejos del barrido de machines, que va en el segundo 0
        unique=True,
        run_at_startup=False,
    )
