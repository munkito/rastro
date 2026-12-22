"""Una actualización de un conjunto de datos (F6b-1 D2; ADR 0015): reservar, descargar, analizar
en el proceso hijo, validar, cargar y cambiar de generación. Lo llama el job `refresh_dataset`.

- Solo una a la vez por conjunto: se reserva con `UPDATE … WHERE status <> 'running'`.
- Un fallo (descarga, análisis, carga o plazo total de 10 min) deja `status = failed` con el
  motivo y la generación anterior intacta; nunca deja el conjunto vacío.
- Los temporales van a una carpeta propia que se borra siempre.
"""

import asyncio
import tempfile
import time
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from redis.asyncio import Redis
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from rastro_api.core.audit.log import record
from rastro_api.core.datasets import child, fetch, load
from rastro_api.core.datasets.registry import DatasetEntry, DatasetRegistry
from rastro_api.core.datasets.state import off_reason
from rastro_api.core.transforms.source_limits import ContactEmailMissing
from rastro_api.db.dataset_models import Dataset, DatasetPartition
from rastro_api.logging_setup import log
from rastro_sdk.datasets_spec import load_dataset_function
from rastro_sdk.errors import CatalogError
from rastro_sdk.loader import load_manifest

TOTAL_TIMEOUT = 10 * 60.0
DAILY_BATCH = 7  # días por job en el relleno del modo daily
FAILED_RETRY = timedelta(hours=1)  # tras un fallo, como mucho una hora hasta el siguiente intento
MAX_ERROR = 1000


@dataclass(frozen=True)
class RefreshDeps:
    engine: AsyncEngine
    registry: DatasetRegistry
    contact_email: str | None = None
    source_stub: str | None = None
    allow: tuple[str, ...] = ()
    redis: Redis | None = None
    mem_mb: int = 512
    datasets_on: bool = True
    total_timeout: float = TOTAL_TIMEOUT
    parse_timeout: float = TOTAL_TIMEOUT
    tmp_root: str | None = None


@dataclass(frozen=True)
class Outcome:
    status: str  # ok | unchanged | failed | busy | off | missing
    more: bool = False  # daily: quedan días por rellenar (el job encola el siguiente)
    records: int = 0
    generation: int = 0


class _Fail(Exception):
    pass


def current_settings(entry: DatasetEntry, row: Dataset) -> dict[str, Any]:
    return {**entry.spec.settings_defaults(), **(row.settings or {})}


async def _claim(deps: RefreshDeps, entry: DatasetEntry, now: datetime) -> Dataset | None:
    async with AsyncSession(deps.engine, expire_on_commit=False) as db:
        await deps.registry.sync_rows(db)
        row = (
            await db.execute(
                update(Dataset)
                .where(Dataset.id == entry.id, Dataset.status != "running")
                .values(status="running", started_at=now)
                .returning(Dataset)
            )
        ).scalar_one_or_none()
        await db.commit()
        return row


async def _release(deps: RefreshDeps, dataset_id: str, values: dict[str, Any]) -> None:
    async with AsyncSession(deps.engine) as db:
        await db.execute(update(Dataset).where(Dataset.id == dataset_id).values(**values))
        await db.commit()


def _parse_job(
    deps: RefreshDeps,
    entry: DatasetEntry,
    files: Mapping[str, Path],
    settings: Mapping[str, Any],
    partition: str | None,
    out: Path,
) -> child.ParseJob:
    spec = entry.spec
    return child.ParseJob(
        package_dir=str(entry.package_dir),
        parser=spec.parser,
        files={u: str(p) for u, p in files.items()},
        settings=dict(settings),
        partition=partition,
        out=str(out),
        max_records=spec.max_records,
        mem_mb=deps.mem_mb,
        cpu_seconds=int(deps.parse_timeout) + 1,
        max_output_bytes=16 * spec.max_bytes + 64 * 1024 * 1024,
    )


async def _parse_and_write(
    deps: RefreshDeps,
    entry: DatasetEntry,
    tmp: Path,
    files: Mapping[str, Path],
    settings: Mapping[str, Any],
    generation: int,
    partition: str | None,
) -> load.LoadStats:
    out = tmp / f"records-{partition or 'all'}.jsonl"
    try:
        job = _parse_job(deps, entry, files, settings, partition, out)
        path = await child.run_parser(job, timeout=deps.parse_timeout)
        await load.drop_generation(deps.engine, entry.id, generation)  # restos de un corte
        return await load.write_generation(
            deps.engine,
            entry.id,
            generation,
            path,
            max_records=entry.spec.max_records,
            partition=partition or "",
        )
    except (child.ParseFailed, load.LoadFailed) as exc:
        await load.drop_generation(deps.engine, entry.id, generation)
        raise _Fail(str(exc)) from None
    except BaseException:
        await asyncio.shield(load.drop_generation(deps.engine, entry.id, generation))
        raise
    finally:
        out.unlink(missing_ok=True)


async def _snapshot(
    deps: RefreshDeps, entry: DatasetEntry, row: Dataset, client: Any, tmp: Path, now: datetime
) -> Outcome:
    spec = entry.spec
    single = len(spec.urls) == 1
    files: dict[str, Path] = {}
    etag = last_modified = None
    for i, url in enumerate(spec.urls):
        dest = tmp / f"file-{i}"
        res = await fetch.download(
            client,
            url,
            spec.hosts,
            dest,
            etag=row.etag if single and row.generation_at else None,
            last_modified=row.last_modified if single and row.generation_at else None,
        )
        if single and res.unchanged:
            return Outcome("unchanged", records=int(row.records), generation=row.generation)
        etag, last_modified = (res.etag, res.last_modified) if single else (None, None)
        files[url] = dest
    gen = row.generation + 1
    stats = await _parse_and_write(deps, entry, tmp, files, current_settings(entry, row), gen, None)
    old = await load.swap(
        deps.engine,
        entry.id,
        gen,
        records=stats.records,
        now=now,
        values={"etag": etag, "last_modified": last_modified},
    )
    if stats.discarded:
        log.warning("dataset.records_discarded", dataset=entry.id, discarded=stats.discarded)
    if old and old != gen:
        await load.drop_generation(deps.engine, entry.id, old)
    return Outcome("ok", records=stats.records, generation=gen)


def _days_wanted(today: date, backfill: int) -> list[date]:
    return [today - timedelta(days=i) for i in range(max(1, backfill))]


async def _daily(
    deps: RefreshDeps, entry: DatasetEntry, row: Dataset, client: Any, tmp: Path, now: datetime
) -> Outcome:
    spec = entry.spec
    settings = current_settings(entry, row)
    try:
        backfill = max(1, min(int(settings.get("backfill_days", 90)), 3650))
    except (TypeError, ValueError):
        backfill = 90
    try:
        assert spec.day_urls
        urls_for_day = load_dataset_function(load_manifest(entry.package_dir), spec.day_urls)
    except (CatalogError, AssertionError):
        raise _Fail("no se pudo cargar urls_for_day del paquete") from None
    today = now.astimezone(UTC).date()
    wanted = _days_wanted(today, backfill)
    oldest = wanted[-1].isoformat()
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
    missing = [d for d in wanted if d == today or done.get(d.isoformat()) not in ("ok", "empty")]
    batch, rest = missing[:DAILY_BATCH], missing[DAILY_BATCH:]
    errors: list[str] = []

    async def fetch_one(url: str) -> bytes:
        return await fetch.fetch_bytes(client, url, spec.hosts)

    for day in batch:
        part = day.isoformat()
        status, count, error = "ok", 0, None
        try:
            urls = list(await urls_for_day(day, fetch_one))
            if not urls:
                status = "empty"
            else:
                files = {}
                for i, url in enumerate(urls[:50]):
                    dest = tmp / f"{part}-{i}"
                    await fetch.download(client, url, spec.hosts, dest, accept=fetch.DAILY_ACCEPT)
                    files[url] = dest
                temp_gen = -int(time.time() * 1000)
                stats = await _parse_and_write(deps, entry, tmp, files, settings, temp_gen, part)
                await load.swap_partition(deps.engine, entry.id, temp_gen, part, now=now)
                count = stats.records
        except (fetch.FetchError, _Fail) as exc:
            status, error = "failed", str(exc)[:MAX_ERROR]
            errors.append(f"{part}: {error}")
        except Exception as exc:  # urls_for_day es del paquete
            status, error = "failed", f"urls_for_day lanzó {type(exc).__name__}"
            errors.append(f"{part}: {error}")
        await _set_partition(deps, entry.id, part, status, count, error, now)
    await _purge_old(deps, entry.id, oldest, now)
    if errors:
        raise _Fail("; ".join(errors)[:MAX_ERROR])
    async with AsyncSession(deps.engine) as db:
        fresh = await db.get(Dataset, entry.id)
        records = int(fresh.records) if fresh else 0
        gen = fresh.generation if fresh else 0
        if fresh is not None and fresh.generation_at is None:
            fresh.generation, fresh.generation_at = max(1, gen), now  # todo vacío: ya hay datos
            gen = fresh.generation
            await db.commit()
    return Outcome("ok", more=bool(rest), records=records, generation=gen)


async def _set_partition(
    deps: RefreshDeps,
    dataset_id: str,
    part: str,
    status: str,
    count: int,
    error: str | None,
    now: datetime,
) -> None:
    from sqlalchemy.dialects.postgresql import insert

    values = {"status": status, "records": count, "error": error, "fetched_at": now}
    async with AsyncSession(deps.engine) as db:
        await db.execute(
            insert(DatasetPartition)
            .values(dataset_id=dataset_id, partition=part, **values)
            .on_conflict_do_update(index_elements=["dataset_id", "partition"], set_=values)
        )
        await db.commit()


async def _purge_old(deps: RefreshDeps, dataset_id: str, oldest: str, now: datetime) -> None:
    """Los días fuera de la ventana de relleno se borran (minimización, F6b-1-PLAN §4)."""
    from sqlalchemy import delete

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


async def _audit(deps: RefreshDeps, action: str, dataset_id: str, details: dict[str, Any]) -> None:
    async with AsyncSession(deps.engine) as db:
        record(
            db, actor="system", actor_kind="system", action=action, target=dataset_id,
            details=details,
        )  # fmt: skip
        await db.commit()


async def refresh(
    deps: RefreshDeps, dataset_id: str, *, package_on: bool, now: datetime | None = None
) -> Outcome:
    """Actualiza el conjunto. No lanza: el resultado y el error quedan en `datasets`."""
    entry = deps.registry.get(dataset_id)
    if entry is None:
        return Outcome("missing")
    now = now or datetime.now(UTC)
    row = await _claim(deps, entry, now)
    if row is None:
        return Outcome("busy")
    if off_reason(entry, row, package_on=package_on, datasets_on=deps.datasets_on):
        await _release(deps, entry.id, {"status": "idle", "started_at": None})
        return Outcome("off")
    started = time.monotonic()
    every = timedelta(seconds=entry.spec.refresh_seconds)
    try:
        with tempfile.TemporaryDirectory(prefix="rastro-ds-", dir=deps.tmp_root) as tmp:
            async with asyncio.timeout(deps.total_timeout):
                client = fetch.make_client(
                    entry,
                    contact_email=deps.contact_email,
                    source_stub=deps.source_stub,
                    allow=deps.allow,
                    redis=deps.redis,
                )
                async with client:
                    run = _snapshot if entry.spec.mode == "snapshot" else _daily
                    out = await run(deps, entry, row, client, Path(tmp), now)
    except (fetch.FetchError, _Fail, ContactEmailMissing, TimeoutError) as exc:
        msg = "la actualización pasó del plazo total" if isinstance(exc, TimeoutError) else str(exc)
        return await _failed(deps, entry, msg, now, every)
    except Exception as exc:  # nunca queda «en curso»
        log.error("dataset.unexpected", dataset=entry.id, error=type(exc).__name__)
        return await _failed(deps, entry, f"error interno ({type(exc).__name__})", now, every)
    finished = datetime.now(UTC)
    await _release(
        deps,
        entry.id,
        {
            "status": "idle",
            "started_at": None,
            "last_success_at": finished,
            "last_error": None,
            "last_error_at": None,
            "next_refresh_at": finished + (timedelta(0) if out.more else every),
        },
    )
    seconds = round(time.monotonic() - started, 1)
    details = {"generation": out.generation, "records": out.records, "outcome": out.status}
    await _audit(deps, "dataset.refreshed", entry.id, {**details, "seconds": seconds})
    log.info("dataset.refreshed", dataset=entry.id, **details, seconds=seconds)
    return out


async def _failed(
    deps: RefreshDeps, entry: DatasetEntry, msg: str, now: datetime, every: timedelta
) -> Outcome:
    msg = msg[:MAX_ERROR]
    await _release(
        deps,
        entry.id,
        {
            "status": "failed",
            "started_at": None,
            "last_error": msg,
            "last_error_at": datetime.now(UTC),
            "next_refresh_at": now + min(every, FAILED_RETRY),
        },
    )
    await _audit(deps, "dataset.failed", entry.id, {"error": msg[:300]})
    log.warning("dataset.failed", dataset=entry.id, error=msg[:300])
    return Outcome("failed")
