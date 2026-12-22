"""Modo `daily` de una actualización (F6b-1 D2; ADR 0015): un día por partición, relleno por
tandas, días vacíos y fallidos y purga fuera de la ventana.

Topes (escaneo de seguridad del 22/12/2026, F2 y F4):
- `urls_for_day` corre en un proceso hijo con límites (`day_child.py`) y el índice del día tiene
  su propio tope (`day_child.INDEX_MAX_BYTES`);
- los ficheros de un día suman como mucho `max_bytes` del conjunto y se borran nada más
  cargarlo: en disco solo hay un día a la vez;
- un job descarga como mucho `JOB_BUDGET_FACTOR x max_bytes`; al llegar, los días que quedan
  pasan al job siguiente (`more`).
"""

import time
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.datasets import day_child, fetch, load
from rastro_api.core.datasets.base import (
    MAX_ERROR,
    Fail,
    Outcome,
    RefreshDeps,
    current_settings,
    parse_and_write,
)
from rastro_api.core.datasets.registry import DatasetEntry
from rastro_api.db.dataset_models import Dataset, DatasetPartition

DAILY_BATCH = 7  # días por job en el relleno del modo daily
JOB_BUDGET_FACTOR = 4  # bytes descargados por job: este factor por `max_bytes` del conjunto


def _days_wanted(today: date, backfill: int) -> list[date]:
    return [today - timedelta(days=i) for i in range(max(1, backfill))]


def _backfill(settings: dict[str, Any]) -> int:
    try:
        return max(1, min(int(settings.get("backfill_days", 90)), 3650))
    except (TypeError, ValueError):
        return 90


async def _missing(deps: RefreshDeps, entry: DatasetEntry, wanted: list[date]) -> list[date]:
    async with AsyncSession(deps.engine) as db:
        done = dict(
            (
                await db.execute(
                    select(DatasetPartition.partition, DatasetPartition.status).where(
                        DatasetPartition.dataset_id == entry.id
                    )
                )
            ).all()
        )
    today = wanted[0]
    return [d for d in wanted if d == today or done.get(d.isoformat()) not in ("ok", "empty")]


async def _one_day(
    deps: RefreshDeps,
    entry: DatasetEntry,
    client: Any,
    tmp: Path,
    day: date,
    settings: dict[str, Any],
    now: datetime,
) -> tuple[int, int]:
    """Carga un día. Devuelve (registros, bytes descargados); 0 URL es un día vacío (-1)."""
    spec = entry.spec
    part = day.isoformat()

    async def fetch_index(url: str) -> bytes:
        return await fetch.fetch_bytes(
            client, url, spec.hosts, max_bytes=min(day_child.INDEX_MAX_BYTES, spec.max_bytes)
        )

    assert spec.day_urls
    job = day_child.DayJob(str(entry.package_dir), spec.day_urls, part, deps.mem_mb)
    try:
        urls = await day_child.urls_in_child(
            job, fetch_index, err_path=tmp / f"day-{part}.err", timeout=deps.parse_timeout
        )
    except day_child.DayFailed as exc:
        raise Fail(str(exc)) from None
    if not urls:
        return -1, 0
    budget = fetch.Budget(spec.max_bytes)
    files: dict[str, Path] = {}
    try:
        for i, url in enumerate(urls):
            dest = tmp / f"{part}-{i}"
            files[url] = dest
            await fetch.download(
                client, url, spec.hosts, dest, accept=fetch.DAILY_ACCEPT, budget=budget
            )
        temp_gen = -int(time.time() * 1000)
        stats = await parse_and_write(deps, entry, tmp, files, settings, temp_gen, part)
        await load.swap_partition(deps.engine, entry.id, temp_gen, part, now=now)
        return stats.records, budget.used
    finally:
        for path in files.values():  # en disco, solo un día a la vez (F2)
            path.unlink(missing_ok=True)


async def run_daily(
    deps: RefreshDeps, entry: DatasetEntry, row: Dataset, client: Any, tmp: Path, now: datetime
) -> Outcome:
    settings = current_settings(entry, row)
    if not entry.spec.day_urls:
        raise Fail("no se pudo cargar urls_for_day del paquete")
    wanted = _days_wanted(now.astimezone(UTC).date(), _backfill(settings))
    missing = await _missing(deps, entry, wanted)
    batch = missing[:DAILY_BATCH]
    budget = JOB_BUDGET_FACTOR * entry.spec.max_bytes
    used = done = 0
    errors: list[str] = []
    for day in batch:
        if used >= budget:  # tope del job: el resto, en el siguiente
            break
        done += 1
        part = day.isoformat()
        status, count, error = "ok", 0, None
        try:
            count, size = await _one_day(deps, entry, client, tmp, day, settings, now)
            used += size
            if count < 0:
                status, count = "empty", 0
        except (fetch.FetchError, Fail) as exc:
            status, error = "failed", str(exc)[:MAX_ERROR]
            errors.append(f"{part}: {error}")
        await _set_partition(deps, entry.id, part, status, count, error, now)
    await _purge_old(deps, entry.id, wanted[-1].isoformat())
    if errors:
        raise Fail("; ".join(errors)[:MAX_ERROR])
    async with AsyncSession(deps.engine) as db:
        fresh = await db.get(Dataset, entry.id)
        records = int(fresh.records) if fresh else 0
        gen = fresh.generation if fresh else 0
        if fresh is not None and fresh.generation_at is None:
            fresh.generation, fresh.generation_at = max(1, gen), now  # todo vacío: ya hay datos
            gen = fresh.generation
            await db.commit()
    return Outcome("ok", more=done < len(missing), records=records, generation=gen)


async def _set_partition(
    deps: RefreshDeps,
    dataset_id: str,
    part: str,
    status: str,
    count: int,
    error: str | None,
    now: datetime,
) -> None:
    values = {"status": status, "records": count, "error": error, "fetched_at": now}
    async with AsyncSession(deps.engine) as db:
        await db.execute(
            insert(DatasetPartition)
            .values(dataset_id=dataset_id, partition=part, **values)
            .on_conflict_do_update(index_elements=["dataset_id", "partition"], set_=values)
        )
        await db.commit()


async def _purge_old(deps: RefreshDeps, dataset_id: str, oldest: str) -> None:
    """Los días fuera de la ventana de relleno se borran (minimización, F6b-1-PLAN §4)."""
    async with AsyncSession(deps.engine) as db:
        old = list(
            (
                await db.scalars(
                    select(DatasetPartition.partition).where(
                        DatasetPartition.dataset_id == dataset_id,
                        DatasetPartition.partition < oldest,
                    )
                )
            ).all()
        )
        row = await db.get(Dataset, dataset_id)
        gen = row.generation if row else 0
    for part in old:
        await load.drop_generation(deps.engine, dataset_id, gen, part)
    if old:
        async with AsyncSession(deps.engine) as db:
            await db.execute(
                delete(DatasetPartition).where(
                    DatasetPartition.dataset_id == dataset_id, DatasetPartition.partition < oldest
                )
            )
            row = await db.get(Dataset, dataset_id)
            if row is not None:
                row.records = await load.count_records(db, dataset_id, gen)
            await db.commit()
