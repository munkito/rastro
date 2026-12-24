"""Una actualización de un conjunto de datos (F6b-1 D2; ADR 0015): reservar, descargar, analizar
en el proceso hijo, validar, cargar y cambiar de generación. Lo llama el job `refresh_dataset`.

- Solo una a la vez por conjunto: se reserva con `UPDATE … WHERE status <> 'running'`.
- Un fallo (descarga, análisis, carga o plazo total de 10 min) deja `status = failed` con el
  motivo y la generación anterior intacta; nunca deja el conjunto vacío.
- La reserva se libera en cualquier salida, también si el job se cancela (arq al vencer su
  plazo): la escritura va protegida con `asyncio.shield` (escaneo del 22/12/2026, F1). Si aun así
  queda colgada (el proceso muere), la falla el barrido (`stuck.fail_stuck`).
- Al empezar se borran las generaciones que no son la vigente (restos de un corte) y el borrado
  de la generación sustituida va protegido (F8).
- Los temporales van a una carpeta propia que se borra siempre.
"""

import asyncio
import tempfile
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core import tmpsweep
from rastro_api.core.audit.log import record
from rastro_api.core.datasets import fetch, load
from rastro_api.core.datasets.base import (
    FAILED_RETRY,
    MAX_ERROR,
    TOTAL_TIMEOUT,
    Fail,
    Outcome,
    RefreshDeps,
    current_settings,
    parse_and_write,
)
from rastro_api.core.datasets.daily import run_daily
from rastro_api.core.datasets.file_refresh import run_file
from rastro_api.core.datasets.registry import DatasetEntry
from rastro_api.core.datasets.state import off_reason
from rastro_api.core.transforms.source_limits import ContactEmailMissing
from rastro_api.db.dataset_models import Dataset
from rastro_api.logging_setup import log

STALE_TMP_SECONDS = 6 * 3600
__all__ = ["FAILED_RETRY", "TOTAL_TIMEOUT", "Outcome", "RefreshDeps", "refresh"]

CANCELLED = "actualización cancelada (plazo del job o parada del worker)"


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


async def _release_now(deps: RefreshDeps, dataset_id: str, values: dict[str, Any]) -> None:
    async with AsyncSession(deps.engine) as db:
        await db.execute(update(Dataset).where(Dataset.id == dataset_id).values(**values))
        await db.commit()


async def _release(deps: RefreshDeps, dataset_id: str, values: dict[str, Any]) -> None:
    """Suelta la reserva aunque la tarea se cancele a medias (la escritura sigue protegida)."""
    await asyncio.shield(_release_now(deps, dataset_id, values))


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
    stats = await parse_and_write(deps, entry, tmp, files, current_settings(entry, row), gen, None)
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
    if old and old != gen:  # protegido: una cancelación aquí no deja la generación vieja (F8)
        await asyncio.shield(load.drop_generation(deps.engine, entry.id, old))
    return Outcome("ok", records=stats.records, generation=gen)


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
        # restos de un worker muerto a mitad: el volumen sobrevive a los reinicios (F8)
        tmpsweep.sweep(deps.tmp_root, "rastro-ds-", max(STALE_TMP_SECONDS, 2 * deps.total_timeout))
        with tempfile.TemporaryDirectory(prefix="rastro-ds-", dir=deps.tmp_root) as tmp:
            async with asyncio.timeout(deps.total_timeout):
                # restos de cortes anteriores: solo queda la generación vigente (F8)
                await load.drop_other_generations(deps.engine, entry.id, keep=row.generation)
                client = fetch.make_client(
                    entry,
                    contact_email=deps.contact_email,
                    source_stub=deps.source_stub,
                    allow=deps.allow,
                    redis=deps.redis,
                )
                async with client:
                    run = {"snapshot": _snapshot, "file": run_file}.get(entry.spec.mode, run_daily)
                    out = await run(deps, entry, row, client, Path(tmp), now)
    except (fetch.FetchError, Fail, ContactEmailMissing, TimeoutError) as exc:
        msg = "la actualización pasó del plazo total" if isinstance(exc, TimeoutError) else str(exc)
        return await _failed(deps, entry, msg, now, every)
    except Exception as exc:  # nunca queda «en curso»
        log.error("dataset.unexpected", dataset=entry.id, error=type(exc).__name__)
        return await _failed(deps, entry, f"error interno ({type(exc).__name__})", now, every)
    except BaseException:  # cancelación del job (F1): se libera la reserva y se propaga
        await _release(deps, entry.id, _failed_values(CANCELLED, now, every))
        log.warning("dataset.cancelled", dataset=entry.id)
        raise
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
    await _release(deps, entry.id, _failed_values(msg, now, every))
    await _audit(deps, "dataset.failed", entry.id, {"error": msg[:300]})
    log.warning("dataset.failed", dataset=entry.id, error=msg[:300])
    return Outcome("failed")


def _failed_values(msg: str, now: datetime, every: timedelta) -> dict[str, Any]:
    return {
        "status": "failed",
        "started_at": None,
        "last_error": msg[:MAX_ERROR],
        "last_error_at": datetime.now(UTC),
        "next_refresh_at": now + min(every, FAILED_RETRY),
    }
