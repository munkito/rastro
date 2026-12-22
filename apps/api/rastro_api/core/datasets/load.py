"""Validación y carga de una generación de un conjunto de datos (F6b-1 D2; ADR 0015 punto 6).

El padre lee el JSON Lines del proceso hijo y valida cada línea otra vez (`record_from_dict`):
forma, tamaños, `max_records` y claves repetidas. Los registros malos se descartan con aviso; si
pasan del 1 % la carga falla. Se escribe en tandas de 5.000, cada una en su transacción, con una
generación que nadie lee todavía:

- `snapshot`: la generación nueva es `datasets.generation + 1`; `swap` la hace vigente en una
  transacción y después se borra la anterior por tandas.
- `daily`: el día se carga con una generación temporal negativa; `swap_partition` borra el día
  viejo y pasa el nuevo a la generación vigente en una sola transacción.

Un fallo borra lo escrito a medias (`drop_generation`) y deja la generación vigente intacta.
"""

import json
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy import delete, insert, select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from rastro_api.db.dataset_models import Dataset, DatasetName, DatasetRecordRow
from rastro_sdk.datasets import (
    DatasetRecordError,
    DatasetRecordIn,
    normalize_name,
    record_from_dict,
)

BATCH = 5000
DELETE_BATCH = 5000
MAX_DISCARD_RATIO = 0.01
MAX_LINE = 256 * 1024  # 16 KiB de data + 50 alias de 512 caracteres, con holgura


class LoadFailed(Exception):
    """La generación no se carga; el texto es para `datasets.last_error`."""


@dataclass
class LoadStats:
    records: int = 0
    discarded: int = 0
    reasons: dict[str, int] = field(default_factory=dict)

    def discard(self, reason: str) -> None:
        self.discarded += 1
        field_name = reason.split(":", 1)[0][:40]
        self.reasons[field_name] = self.reasons.get(field_name, 0) + 1


def read_lines(path: Path, stats: LoadStats) -> Iterator[DatasetRecordIn]:
    """Registros válidos del JSON Lines; los demás, a `stats`. Una línea gigante se salta."""
    with path.open("r", encoding="utf-8", errors="replace") as f:
        while True:
            line = f.readline(MAX_LINE)
            if not line:
                return
            if not line.endswith("\n") and len(line) >= MAX_LINE:
                stats.discard("línea: demasiado larga")
                while (rest := f.readline(MAX_LINE)) and not rest.endswith("\n"):
                    pass
                continue
            if not line.strip():
                continue
            try:
                yield record_from_dict(json.loads(line))
            except (ValueError, DatasetRecordError) as exc:
                stats.discard(str(exc) if isinstance(exc, DatasetRecordError) else "json: ilegible")


def _names(rec: DatasetRecordIn) -> list[str]:
    seen: dict[str, None] = {}
    for text in (rec.name, *rec.aliases):
        norm = normalize_name(text)
        if norm:
            seen[norm] = None
    return list(seen)


async def _write_batch(
    db: AsyncSession, dataset_id: str, generation: int, partition: str, batch: list[DatasetRecordIn]
) -> None:
    rows = [
        {
            "dataset_id": dataset_id,
            "generation": generation,
            "partition": partition,
            "key": r.key,
            "name": r.name,
            "kind": r.kind,
            "aliases": list(r.aliases),
            "data": dict(r.data),
        }
        for r in batch
    ]
    ids = (
        (
            await db.execute(
                insert(DatasetRecordRow).returning(
                    DatasetRecordRow.id, sort_by_parameter_order=True
                ),
                rows,
            )
        )
        .scalars()
        .all()
    )
    names: list[dict[str, Any]] = [
        {"record_id": rid, "dataset_id": dataset_id, "generation": generation, "name_norm": n}
        for rid, rec in zip(ids, batch, strict=True)
        for n in _names(rec)
    ]
    if names:
        await db.execute(insert(DatasetName), names)


async def write_generation(
    engine: AsyncEngine,
    dataset_id: str,
    generation: int,
    path: Path,
    *,
    max_records: int,
    partition: str = "",
) -> LoadStats:
    """Escribe los registros de `path` en `generation` (sin hacerla vigente). `LoadFailed` si
    pasan de `max_records` o se descarta más del 1 %; quien llama borra lo escrito."""
    stats = LoadStats()
    keys: set[str] = set()
    batch: list[DatasetRecordIn] = []

    async def flush() -> None:
        async with AsyncSession(engine) as db:
            await _write_batch(db, dataset_id, generation, partition, batch)
            await db.commit()
        batch.clear()

    for rec in read_lines(path, stats):
        if rec.key in keys:
            stats.discard("key: repetida")
            continue
        keys.add(rec.key)
        stats.records += 1
        if stats.records > max_records:
            raise LoadFailed(f"más de {max_records} registros")
        batch.append(rec)
        if len(batch) >= BATCH:
            await flush()
    if batch:
        await flush()
    total = stats.records + stats.discarded
    if total and stats.discarded / total > MAX_DISCARD_RATIO:
        raise LoadFailed(
            f"{stats.discarded} de {total} registros no válidos (más del 1 %): "
            + ", ".join(f"{k}: {v}" for k, v in sorted(stats.reasons.items()))
        )
    return stats


async def drop_generation(
    engine: AsyncEngine, dataset_id: str, generation: int, partition: str | None = None
) -> int:
    """Borra por tandas los registros (y sus nombres) de una generación. Devuelve cuántos."""
    total = 0
    while True:
        async with AsyncSession(engine) as db:
            q = select(DatasetRecordRow.id).where(
                DatasetRecordRow.dataset_id == dataset_id, DatasetRecordRow.generation == generation
            )
            if partition is not None:
                q = q.where(DatasetRecordRow.partition == partition)
            ids = list((await db.scalars(q.limit(DELETE_BATCH))).all())
            if not ids:
                return total
            await db.execute(delete(DatasetName).where(DatasetName.record_id.in_(ids)))
            await db.execute(delete(DatasetRecordRow).where(DatasetRecordRow.id.in_(ids)))
            await db.commit()
            total += len(ids)


async def swap(
    engine: AsyncEngine,
    dataset_id: str,
    generation: int,
    *,
    records: int,
    now: datetime,
    values: dict[str, Any],
) -> int:
    """Hace vigente `generation` en una transacción. Devuelve la generación anterior."""
    async with AsyncSession(engine) as db:
        row = await db.get(Dataset, dataset_id, with_for_update=True)
        assert row is not None
        old = row.generation
        row.generation, row.generation_at, row.records = generation, now, records
        for k, v in values.items():
            setattr(row, k, v)
        await db.commit()
    return old


async def swap_partition(
    engine: AsyncEngine, dataset_id: str, temp_generation: int, partition: str, *, now: datetime
) -> int:
    """`daily`: el día cargado en `temp_generation` sustituye al vigente, en una transacción.
    Devuelve los registros del conjunto tras el cambio."""
    async with AsyncSession(engine) as db:
        row = await db.get(Dataset, dataset_id, with_for_update=True)
        assert row is not None
        if row.generation <= 0:
            row.generation = 1
        gen = row.generation
        old = select(DatasetRecordRow.id).where(
            DatasetRecordRow.dataset_id == dataset_id,
            DatasetRecordRow.generation == gen,
            DatasetRecordRow.partition == partition,
        )
        await db.execute(delete(DatasetName).where(DatasetName.record_id.in_(old)))
        await db.execute(
            delete(DatasetRecordRow).where(
                DatasetRecordRow.dataset_id == dataset_id,
                DatasetRecordRow.generation == gen,
                DatasetRecordRow.partition == partition,
            )
        )
        for model in (DatasetRecordRow, DatasetName):
            await db.execute(
                update(model)
                .where(model.dataset_id == dataset_id, model.generation == temp_generation)
                .values(generation=gen)
            )
        count = await count_records(db, dataset_id, gen)
        row.records, row.generation_at = count, now
        await db.commit()
    return count


async def count_records(db: AsyncSession, dataset_id: str, generation: int) -> int:
    from sqlalchemy import func

    return int(
        await db.scalar(
            select(func.count())
            .select_from(DatasetRecordRow)
            .where(
                DatasetRecordRow.dataset_id == dataset_id,
                DatasetRecordRow.generation == generation,
            )
        )
        or 0
    )
