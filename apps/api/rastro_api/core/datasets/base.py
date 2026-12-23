"""Piezas comunes de una actualización (F6b-1 D2; ADR 0015): dependencias, resultado, error de
la actualización y el paso «analizar en el hijo y escribir una generación», que usan los modos
`snapshot` (`refresh.py`) y `daily` (`daily.py`)."""

import asyncio
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Any

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncEngine

from rastro_api.core.datasets import child, load
from rastro_api.core.datasets.registry import DatasetEntry, DatasetRegistry
from rastro_api.db.dataset_models import Dataset

TOTAL_TIMEOUT = 10 * 60.0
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
    master_key: bytes | None = None  # conjuntos con `auth: source_key` (F6b-3, ADR 0017)
    files_root: str | None = None  # conjuntos en modo `file` (RASTRO_DATASET_FILES_DIR)


@dataclass(frozen=True)
class Outcome:
    status: str  # ok | unchanged | failed | busy | off | missing
    more: bool = False  # daily: quedan días por rellenar (el job encola el siguiente)
    records: int = 0
    generation: int = 0


class Fail(Exception):
    """Fallo de la actualización con un texto apto para `datasets.last_error`."""


def current_settings(entry: DatasetEntry, row: Dataset) -> dict[str, Any]:
    return {**entry.spec.settings_defaults(), **(row.settings or {})}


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


async def parse_and_write(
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
        raise Fail(str(exc)) from None
    except BaseException:
        await asyncio.shield(load.drop_generation(deps.engine, entry.id, generation))
        raise
    finally:
        out.unlink(missing_ok=True)
