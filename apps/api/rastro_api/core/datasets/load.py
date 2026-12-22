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
Al empezar cada actualización se borra cualquier otra generación (`drop_other_generations`).

Los nombres normalizados (`dataset_names`) los calcula el hijo, con sus límites de CPU y memoria,
y van en la línea como `_names`: el padre solo comprueba su forma y su tamaño (`MAX_NORM`), sin
normalizar nada en el bucle del worker (escaneo de seguridad del 22/12/2026, F5).
"""

import json
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy import delete, insert, select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from rastro_api.core.datasets.child import MAX_NORM
from rastro_api.db.dataset_models import Dataset, DatasetName, DatasetRecordRow
from rastro_sdk.datasets import (
    MAX_ALIASES,
    DatasetRecordError,
    DatasetRecordIn,
    record_from_dict,
)

BATCH = 5000
DELETE_BATCH = 5000
MAX_DISCARD_RATIO = 0.01
MAX_LINE = 512 * 1024  # 16 KiB de data + 50 alias y sus normalizados, con holgura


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


def _check_names(raw: object) -> list[str]:
    if not isinstance(raw, list) or len(raw) > 1 + MAX_ALIASES:
        raise DatasetRecordError("_names: debe ser una lista corta")
    for n in raw:
        if not isinstance(n, str) or not n or len(n) > MAX_NORM:
            raise DatasetRecordError("_names: nombre normalizado no válido")
    return list(dict.fromkeys(raw))


Line = tuple[DatasetRecordIn, list[str]]


def read_lines(path: Path, stats: LoadStats) -> Iterator[Line]:
    """Registros válidos del JSON Lines con sus nombres normalizados; los demás, a `stats`.
    Una línea gigante se salta."""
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
                raw = json.loads(line)
                norms = raw.pop("_names", None) if isinstance(raw, dict) else None
                rec = record_from_dict(raw)
                yield rec, _check_names(norms)
            except (ValueError, DatasetRecordError) as exc:
                stats.discard(str(exc) if isinstance(exc, DatasetRecordError) else "json: ilegible")


async def _write_batch(
    db: AsyncSession, dataset_id: str, generation: int, partition: str, batch: list[Line]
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
        for r, _ in batch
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
        for rid, (_, norms) in zip(ids, batch, strict=True)
        for n in norms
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
    batch: list[Line] = []

    async def flush() -> None:
        async with AsyncSession(engine) as db:
            await _write_batch(db, dataset_id, generation, partition, batch)
            await db.commit()
        batch.clear()

    for rec, norms in read_lines(path, stats):
        if rec.key in keys:
            stats.discard("key: repetida")
            continue
        keys.add(rec.key)
        stats.records += 1
        if stats.records > max_records:
            raise LoadFailed(f"más de {max_records} registros")
        batch.append((rec, norms))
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


async def drop_other_generations(engine: AsyncEngine, dataset_id: str, *, keep: int) -> int:
    """Borra todas las generaciones del conjunto salvo `keep` (la vigente): restos de cortes,
    cancelaciones o temporales del modo `daily`. Lo llama la actualización con la reserva puesta,
    así que no hay otra escribiendo. Devuelve cuántos registros borró."""
    async with AsyncSession(engine) as db:
        gens = list(
            (
                await db.scalars(
                    select(DatasetRecordRow.generation)
                    .where(
                        DatasetRecordRow.dataset_id == dataset_id,
                        DatasetRecordRow.generation != keep,
                    )
                    .distinct()
                )
            ).all()
        )
        await db.commit()
    total = 0
    for gen in gens:
        total += await drop_generation(engine, dataset_id, gen)
    if total:
        from rastro_api.logging_setup import log

        log.warning("dataset.stray_generations_dropped", dataset=dataset_id, records=total)
    return total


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
