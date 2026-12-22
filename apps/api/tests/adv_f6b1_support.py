"""Soporte de las pruebas adversariales de conjuntos de datos (F6b-1, área 1): paquete de prueba
`dtest` en una carpeta temporal, `refresh` con dependencias de prueba y lectura de la fila."""

import asyncio
from pathlib import Path
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.datasets.refresh import refresh
from rastro_api.db.base import get_engine
from rastro_api.db.dataset_models import Dataset, DatasetRecordRow
from tests.dataset_fixtures import CSV, URL, deps, registry_in, wipe_datasets

ID = "dtest.lista"
__all__ = ["CSV", "ID", "URL", "Env", "wipe_datasets"]


class Env:
    """Registro de `dtest` + `refresh` repetible contra la BD de pruebas."""

    def __init__(self, tmp: Path, **over: Any) -> None:
        self.tmp = tmp
        self.registry = registry_in(tmp / "plugins", **over)

    async def sync(self) -> None:
        async with AsyncSession(get_engine()) as db:
            await self.registry.sync_rows(db)
            await db.commit()

    async def set_settings(self, dataset_id: str, values: dict[str, Any]) -> None:
        await self.sync()
        async with AsyncSession(get_engine()) as db:
            found = await db.get(Dataset, dataset_id)
            assert found is not None
            found.settings = values
            await db.commit()

    async def run(self, dataset_id: str = ID, **over: Any) -> Any:
        """Devuelve el resultado de `refresh` o la excepción que lance (nunca debería escapar)."""
        await self.sync()
        d = deps(self.registry, self.tmp / "tmp", **over)
        (self.tmp / "tmp").mkdir(exist_ok=True)
        try:
            return await refresh(d, dataset_id, package_on=True)
        except BaseException as exc:
            return exc


async def row(dataset_id: str = ID) -> Dataset:
    async with AsyncSession(get_engine()) as db:
        found = await db.get(Dataset, dataset_id)
    assert found is not None
    return found


async def count(dataset_id: str = ID, generation: int | None = None) -> int:
    async with AsyncSession(get_engine()) as db:
        q = select(func.count()).select_from(DatasetRecordRow)
        q = q.where(DatasetRecordRow.dataset_id == dataset_id)
        if generation is not None:
            q = q.where(DatasetRecordRow.generation == generation)
        return int(await db.scalar(q) or 0)


async def stray_generations(dataset_id: str = ID) -> int:
    """Registros de generaciones que no son la vigente (basura de una carga a medias)."""
    async with AsyncSession(get_engine()) as db:
        n = await db.scalar(
            text(
                "SELECT count(*) FROM dataset_records r JOIN datasets d ON d.id = r.dataset_id"
                " WHERE r.dataset_id = :i AND r.generation <> d.generation"
            ),
            {"i": dataset_id},
        )
    return int(n or 0)


def is_failed(out: Any) -> bool:
    return not isinstance(out, BaseException) and getattr(out, "status", None) == "failed"


async def sleep_a_bit() -> None:
    await asyncio.sleep(0.05)
