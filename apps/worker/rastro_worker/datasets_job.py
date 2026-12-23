"""Job `refresh_dataset` (F6b-1 D2, ADR 0015): descarga, analiza en un proceso hijo y carga una
generación nueva de un conjunto de datos (`core/datasets/refresh.py`).

Una sola actualización a la vez por worker (descargas de hasta 64 MiB en un contenedor de 1 GiB).
La espera de ese turno tiene tope (`SLOT_WAIT`): pasado, el job acaba con `busy` sin reservar
nada y el barrido lo vuelve a encolar. El plazo del job en arq (`JOB_TIMEOUT`) cubre esa espera,
el plazo total de la actualización y un margen para soltar la reserva (escaneo del 22/12/2026,
F1). En modo `daily`, si quedan días por rellenar, el job encola el siguiente. Al arrancar, los
que quedaron «en curso» pasan a error (`fail_running_datasets`) y su siguiente intento se aplaza
`FAILED_RETRY`: si fue el conjunto el que tumbó el worker, no lo vuelve a tumbar en bucle.

Los temporales van a `RASTRO_DATASET_TMP_DIR` si está puesto (un volumen en disco); si no, a la
carpeta temporal del sistema.
"""

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.datasets.refresh import FAILED_RETRY, TOTAL_TIMEOUT, RefreshDeps, refresh
from rastro_api.core.datasets.registry import DatasetRegistry
from rastro_api.db.base import get_engine
from rastro_api.db.dataset_models import Dataset
from rastro_api.logging_setup import log
from rastro_api.settings import get_settings

JOB_NAME = "refresh_dataset"
INTERRUPTED = "actualización interrumpida: el worker se reinició"
_ONE_AT_A_TIME = asyncio.Semaphore(1)
SLOT_WAIT = 20 * 60.0  # espera máxima del turno
JOB_TIMEOUT = timedelta(seconds=SLOT_WAIT + TOTAL_TIMEOUT + 5 * 60)


def deps_from(ctx: dict[str, Any]) -> RefreshDeps:
    s = get_settings()
    return RefreshDeps(
        engine=get_engine(),
        registry=ctx["datasets"],
        contact_email=s.contact_email,
        source_stub=ctx.get("source_stub"),
        allow=tuple(ctx.get("allow", ())),
        redis=ctx.get("redis"),
        mem_mb=s.dataset_parse_mem_mb,
        datasets_on=s.datasets_enabled,
        tmp_root=s.dataset_tmp_dir or None,
        master_key=ctx.get("master"),  # conjuntos con la clave de su fuente (F6b-3)
        files_root=s.dataset_files_dir or None,
    )


async def refresh_dataset(ctx: dict[str, Any], dataset_id: str, manual: bool = False) -> str:
    """Resultado: `ok`, `unchanged`, `failed`, `busy` (otra en curso), `off` o `missing`."""
    registry: DatasetRegistry | None = ctx.get("datasets")
    if registry is None or registry.get(dataset_id) is None:
        return "missing"
    entry = registry.get(dataset_id)
    assert entry is not None
    try:
        await asyncio.wait_for(_ONE_AT_A_TIME.acquire(), SLOT_WAIT)
    except TimeoutError:
        log.info("dataset.job_busy", dataset=dataset_id, manual=manual)
        return "busy"
    try:
        async with AsyncSession(get_engine()) as db:
            package_on = (await registry.package_enabled(db))[entry.spec.package]
        out = await refresh(deps_from(ctx), dataset_id, package_on=package_on)
    finally:
        _ONE_AT_A_TIME.release()
    if out.more and ctx.get("redis") is not None:  # relleno del modo daily: la tanda siguiente
        await ctx["redis"].enqueue_job(
            JOB_NAME, dataset_id, False, _job_id=f"dataset:{dataset_id}:more"
        )
    log.info("dataset.job_done", dataset=dataset_id, outcome=out.status, manual=manual)
    return out.status


async def fail_running_datasets() -> int:
    """Al arrancar: lo que quedó «en curso» es de un proceso que ya no existe."""
    async with AsyncSession(get_engine()) as db:
        res = await db.execute(
            update(Dataset)
            .where(Dataset.status == "running")
            .values(
                status="failed",
                started_at=None,
                last_error=INTERRUPTED,
                last_error_at=datetime.now(UTC),
                next_refresh_at=datetime.now(UTC) + FAILED_RETRY,
            )
        )
        await db.commit()
    n = int(res.rowcount or 0)  # type: ignore[attr-defined]
    if n:
        log.warning("worker.interrupted_datasets_failed", count=n)
    return n
