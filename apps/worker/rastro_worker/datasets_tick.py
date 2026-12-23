"""Barrido de los conjuntos de datos (F6b-1 D2, ADR 0015): cron de arq cada 5 min.

Con un cerrojo consultivo (`pg_try_advisory_lock`), crea las filas de los conjuntos nuevos y
encola `refresh_dataset` de los encendidos (paquete activo e interruptor propio) y vencidos
(`next_refresh_at` pasado o nunca descargados). Con `RASTRO_DATASETS=off` no hace nada.

Antes, falla las reservas colgadas: un conjunto «en curso» desde hace más de `STUCK_AFTER` (el
plazo total más margen) es de una actualización que ya no existe (escaneo del 22/12/2026, F1).
Su siguiente intento se aplaza como tras cualquier fallo, para que un cuelgue no se repita en
bucle.
"""

from datetime import UTC, datetime, timedelta
from typing import Any

from arq.cron import CronJob, cron
from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.datasets import files
from rastro_api.core.datasets.admin import job_id
from rastro_api.core.datasets.base import FAILED_RETRY, TOTAL_TIMEOUT
from rastro_api.core.datasets.file_expire import expire_files
from rastro_api.core.datasets.registry import DatasetRegistry
from rastro_api.core.datasets.state import off_reason
from rastro_api.db.base import get_engine
from rastro_api.db.dataset_models import Dataset
from rastro_api.logging_setup import log
from rastro_api.settings import get_settings

LOCK = "datasets_tick"
EVERY_MINUTES = 5
STUCK_AFTER = timedelta(seconds=TOTAL_TIMEOUT) + timedelta(minutes=10)
STUCK = "actualización colgada: pasó del plazo total sin terminar"


async def fail_stuck(registry: DatasetRegistry, now: datetime) -> list[str]:
    """Pasa a `failed` los conjuntos «en curso» desde antes de `now - STUCK_AFTER`."""
    async with AsyncSession(get_engine()) as db:
        stuck = list(
            (
                await db.scalars(
                    update(Dataset)
                    .where(Dataset.status == "running", Dataset.started_at < now - STUCK_AFTER)
                    .values(
                        status="failed",
                        started_at=None,
                        last_error=STUCK,
                        last_error_at=now,
                        next_refresh_at=now + FAILED_RETRY,
                    )
                    .returning(Dataset.id)
                )
            ).all()
        )
        for dataset_id in stuck:  # como tras un fallo: un intervalo, como mucho una hora
            entry = registry.get(dataset_id)
            if entry is not None:
                every = timedelta(seconds=entry.spec.refresh_seconds)
                await db.execute(
                    update(Dataset)
                    .where(Dataset.id == dataset_id)
                    .values(next_refresh_at=now + min(every, FAILED_RETRY))
                )
        await db.commit()
    if stuck:
        log.warning("datasets.stuck_failed", datasets=stuck)
    return stuck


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
            now = datetime.now(UTC)
            await fail_stuck(registry, now)
            root = files.root_dir(get_settings().dataset_files_dir or None)
            await expire_files(get_engine(), registry, root, now)  # F6b-3: EULA de GeoLite2
            for dataset_id in await due(registry, now):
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
