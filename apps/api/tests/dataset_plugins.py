"""Ayudas de las pruebas de integración de los conjuntos de los paquetes reales (F6b-1 · fase 3):
registro de conjuntos del repo, actualización contra respx y transform con `ctx.datasets` real."""

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.catalog.service import default_plugins_dir
from rastro_api.core.datasets.refresh import Outcome, refresh
from rastro_api.core.datasets.registry import DatasetRegistry, load_dataset_registry
from rastro_api.db.base import get_engine
from rastro_api.db.dataset_models import Dataset
from rastro_sdk import InEntity
from rastro_sdk.loader import load_manifest
from rastro_sdk.transforms_loader import load_transforms
from rastro_worker.context import WorkerContext
from rastro_worker.transform_sources import datasets_for
from tests.dataset_fixtures import deps, wipe_datasets

CONTACT = "osint@ejemplo.es"


@pytest.fixture
def registry() -> DatasetRegistry:
    return load_dataset_registry(default_plugins_dir())


@pytest.fixture
async def wiped(clean: None) -> AsyncIterator[None]:
    await wipe_datasets()
    yield
    await wipe_datasets()


async def row(dataset_id: str) -> Dataset:
    async with AsyncSession(get_engine()) as db:
        found = await db.get(Dataset, dataset_id)
    assert found is not None
    return found


async def load(registry: DatasetRegistry, tmp: Path, dataset_id: str, **over: Any) -> Outcome:
    """`refresh` con las dependencias de prueba; crea antes la fila del conjunto."""
    async with AsyncSession(get_engine()) as db:
        await registry.sync_rows(db)
        await db.commit()
    now = over.pop("now", None)
    return await refresh(
        deps(registry, tmp, contact_email=CONTACT, **over), dataset_id, package_on=True, now=now
    )


async def enable(dataset_id: str) -> None:
    async with AsyncSession(get_engine()) as db:
        found = await db.get(Dataset, dataset_id)
        assert found is not None
        found.enabled = True
        await db.commit()


async def set_settings(dataset_id: str, values: dict[str, Any]) -> None:
    async with AsyncSession(get_engine()) as db:
        found = (await db.scalars(select(Dataset).where(Dataset.id == dataset_id))).one()
        found.settings = values
        await db.commit()


class Http:
    """`ctx.http` mínimo: contesta lo que diga `handler` (los transforms locales no lo usan)."""

    def __init__(self, handler: Any = None) -> None:
        self.handler = handler

    async def get(self, url: str, **kw: Any) -> Any:
        assert self.handler is not None, f"petición inesperada: {url}"
        return self.handler(url, **kw)


async def run_transform(
    registry: DatasetRegistry,
    package: str,
    transform_id: str,
    entity: InEntity,
    *,
    http: Any = None,
    settings: dict[str, Any] | None = None,
) -> tuple[list[Any], list[tuple[str, str]]]:
    """Ejecuta el transform real del paquete con el lector de conjuntos del worker (PostgreSQL)."""
    pkg = load_manifest(default_plugins_dir() / package)
    spec = next(s for s in load_transforms(pkg) if s.id == transform_id)
    async with AsyncSession(get_engine()) as db:
        reader = await datasets_for(db, registry, spec)
    logs: list[tuple[str, str]] = []

    async def publish(_: dict[str, object]) -> None:
        return None

    ctx = WorkerContext(
        limit=50, settings=settings or {}, api_key=None, http=http or Http(),
        keep_evidence=False, publish=publish, job_id="j", datasets=reader, contact_email=CONTACT,
    )  # fmt: skip
    ctx.log = lambda level, msg: logs.append((level, msg))  # type: ignore[method-assign]
    return await spec.func(entity, ctx), logs
