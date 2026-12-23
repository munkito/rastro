"""Lectura de los conjuntos de datos desde un transform (`ctx.datasets`; F6b-1 D2).

Solo lee la generación vigente (`datasets.generation`), en una transacción: un cambio de
generación a la vez nunca deja ver una a medias. `search` usa `pg_trgm` (`%` con el umbral de
la consulta, que aprovecha el índice GIN, y `similarity()` para la puntuación), con la misma
normalización y la misma fórmula que el lector falso del SDK.

El lector solo abre los conjuntos que el transform declara (`allowed`) y que siguen activos
(paquete encendido, interruptor propio, `RASTRO_DATASETS`); los demás dan `DatasetAccessError`.
"""

import asyncio
from collections.abc import Callable, Collection
from datetime import datetime
from typing import Any

from sqlalchemy import func, select, text, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from rastro_api.core.datasets import files
from rastro_api.core.datasets.registry import DatasetRegistry
from rastro_api.core.datasets.state import is_stale
from rastro_api.db.dataset_models import Dataset, DatasetName, DatasetRecordRow
from rastro_sdk.datasets import (
    DEFAULT_MIN_SCORE,
    DatasetAccessError,
    DatasetHit,
    DatasetNotReady,
    DatasetRecord,
    DatasetStatus,
    RecordKind,
    check_search_args,
    normalize_name,
)

# máximo de candidatos que se puntúan antes de recortar a `limit` (varios nombres por registro)
CANDIDATES = 500


class DbDatasets:
    """`DatasetReader` sobre PostgreSQL. `active` dice qué conjuntos se pueden leer ahora."""

    def __init__(
        self,
        engine: AsyncEngine,
        registry: DatasetRegistry,
        allowed: Collection[str],
        active: Collection[str],
        *,
        now: Callable[[], datetime] | None = None,
        files_root: str | None = None,
    ) -> None:
        self._engine = engine
        self._registry = registry
        self._allowed = frozenset(allowed)
        self._active = frozenset(active)
        self._now = now
        self._files_root = files_root
        # fecha de los datos leídos por el transform: va a la procedencia (docs/api §3)
        self.read_at: dict[str, datetime] = {}

    def _check(self, dataset_id: str) -> None:
        if dataset_id not in self._allowed:
            raise DatasetAccessError(dataset_id)
        if self._registry.get(dataset_id) is None:
            raise DatasetAccessError(dataset_id, "no lo declara ningún paquete")
        if dataset_id not in self._active:
            raise DatasetAccessError(dataset_id, "está desactivado")

    async def _current(self, db: AsyncSession, dataset_id: str) -> Dataset:
        self._check(dataset_id)
        row = await db.get(Dataset, dataset_id)
        if row is None or row.generation_at is None:
            raise DatasetNotReady(dataset_id)
        self.read_at[dataset_id] = row.generation_at
        return row

    async def search(
        self,
        dataset_id: str,
        text_: str,
        *,
        kind: RecordKind | None = None,
        limit: int = 10,
        min_score: int = DEFAULT_MIN_SCORE,
    ) -> list[DatasetHit]:
        check_search_args(limit, min_score)
        query = normalize_name(text_)
        async with AsyncSession(self._engine) as db, db.begin():
            row = await self._current(db, dataset_id)
            if not query:
                return []
            threshold = max(0.0, (min_score - 0.5) / 100)
            await db.execute(
                text("SELECT set_config('pg_trgm.similarity_threshold', :t, true)"),
                {"t": f"{threshold:.4f}"},
            )
            score = func.max(func.similarity(DatasetName.name_norm, query)).label("s")
            best = (
                select(DatasetName.record_id, score)
                .where(
                    DatasetName.dataset_id == dataset_id,
                    DatasetName.generation == row.generation,
                    DatasetName.name_norm.op("%")(query),
                )
                .group_by(DatasetName.record_id)
                .order_by(score.desc())
                .limit(CANDIDATES)
                .subquery()
            )
            q = select(DatasetRecordRow, best.c.s).join(
                best, best.c.record_id == DatasetRecordRow.id
            )
            if kind is not None:
                q = q.where(DatasetRecordRow.kind == kind)
            hits = []
            for rec, sim in (await db.execute(q)).all():
                points = round(100 * float(sim))
                if points < min_score:
                    continue
                hits.append(
                    DatasetHit(
                        rec.key,
                        rec.name,
                        points,
                        rec.data,
                        row.generation_at,
                        rec.kind,  # type: ignore[arg-type]
                        tuple(rec.aliases),
                    )
                )
        hits.sort(key=lambda h: (-h.score, h.key))
        return hits[:limit]

    async def get(self, dataset_id: str, key: str) -> DatasetRecord | None:
        async with AsyncSession(self._engine) as db, db.begin():
            row = await self._current(db, dataset_id)
            rec = await db.scalar(
                select(DatasetRecordRow)
                .where(
                    DatasetRecordRow.dataset_id == dataset_id,
                    DatasetRecordRow.generation == row.generation,
                    DatasetRecordRow.key == key,
                )
                .order_by(DatasetRecordRow.partition.desc())
                .limit(1)
            )
            if rec is None:
                return None
            return DatasetRecord(
                rec.key,
                rec.name,
                rec.kind,  # type: ignore[arg-type]
                tuple(rec.aliases),
                rec.data,
                row.generation_at,
                rec.partition or None,
            )

    async def lookup(self, dataset_id: str, ip: str) -> dict[str, Any] | None:
        """Conjunto en modo `file` (F6b-3 D3): el registro de la red de `ip`. Si el fichero de la
        generación vigente no está (volumen recreado), el conjunto pasa a «sin datos» y se pide
        otra descarga: `DatasetNotReady`."""
        entry = self._registry.get(dataset_id)
        addr = files.parse_ip(ip)  # ValueError antes de tocar la base
        async with AsyncSession(self._engine) as db:
            row = await self._current(db, dataset_id)
            generation = row.generation
        if entry is None or entry.spec.mode != "file":
            raise DatasetAccessError(dataset_id, "no es un conjunto en fichero")
        path = files.gen_path(files.root_dir(self._files_root), dataset_id, generation)
        try:
            return await asyncio.to_thread(files.lookup, path, addr)
        except files.FileMissing:
            await self._forget_generation(dataset_id, generation)
            raise DatasetNotReady(dataset_id) from None

    async def _forget_generation(self, dataset_id: str, generation: int) -> None:
        async with AsyncSession(self._engine) as db:
            await db.execute(
                update(Dataset)
                .where(Dataset.id == dataset_id, Dataset.generation == generation)
                .values(generation_at=None, etag=None, last_modified=None, next_refresh_at=None)
            )
            await db.commit()

    async def status(self, dataset_id: str) -> DatasetStatus:
        self._check(dataset_id)
        entry = self._registry.get(dataset_id)
        assert entry is not None
        seconds = entry.spec.refresh_seconds
        async with AsyncSession(self._engine) as db:
            row = await db.get(Dataset, dataset_id)
        if row is None:
            return DatasetStatus(dataset_id, "idle", None, 0, seconds)
        return DatasetStatus(
            dataset_id,
            row.status,
            row.generation_at,
            int(row.records) if row.generation_at else 0,
            seconds,
            row.last_error,
            is_stale(row, seconds, self._now() if self._now else None),
        )
