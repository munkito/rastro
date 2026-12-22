"""Atribución de la fuente en la procedencia y en los informes (F6b-1 D5; docs/api/F6b-1.md §3):
`provenance[].attribution`, `parameters.dataset_generation_at` de los resultados de un conjunto,
la columna `provenance.attribution`, la exportación y `ReportData.attributions`."""

from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any

import pytest
import respx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.datasets.refresh import refresh
from rastro_api.core.datasets.registry import DatasetRegistry, load_dataset_registry
from rastro_api.core.imports.export import record_of
from rastro_api.core.reports.gather import attributions_of
from rastro_api.core.transforms.registry import TransformRegistry
from rastro_api.db.base import get_engine
from rastro_api.db.graph_models import Provenance
from rastro_api.main import app
from rastro_worker.execute import run_transform
from tests.conftest import Client
from tests.dataset_fixtures import CSV, URL, deps, transforms_in, wipe_datasets
from tests.graph_api_helpers import state
from tests.test_worker_execute import ctx, launch


@pytest.fixture(autouse=True)
async def _wipe(clean: None) -> AsyncIterator[None]:
    await wipe_datasets()
    yield


@pytest.fixture
def plugins(tmp_path: Path) -> Iterator[tuple[TransformRegistry, DatasetRegistry]]:
    old = app.state.transforms
    app.state.transforms = reg = transforms_in(tmp_path / "plugins")
    yield reg, load_dataset_registry(tmp_path / "plugins")
    app.state.transforms = old


async def test_dataset_transform_provenance(
    admin: Client, plugins: tuple[TransformRegistry, DatasetRegistry], tmp_path: Path
) -> None:
    reg, datasets = plugins
    with respx.mock() as mock:
        mock.get(URL).respond(200, content=CSV.encode())
        assert (
            await refresh(deps(datasets, tmp_path), "dtest.lista", package_on=True)
        ).status == "ok"
    gid, run = await launch(admin, "dtest.lista.buscar", ("rastro.Person", "Ana Pérez García"))
    job_ctx: dict[str, Any] = {**ctx(reg), "datasets": datasets}
    assert await run_transform(job_ctx, run["jobs"][0]["id"]) == "done"
    st = await state(admin, gid)
    found = [e for e in st["entities"] if e["type_id"] == "rastro.Phrase"]
    assert [e["value"] for e in found] == ["Pérez García, Ana (100)"]
    prov = found[0]["provenance"][0]
    assert prov["attribution"] == "Datos de Lista (CC0)"
    assert prov["parameters"]["dataset_generation_at"].startswith("20")
    async with AsyncSession(get_engine()) as db:
        rows = (await db.scalars(select(Provenance))).all()
    assert rows and {r.attribution for r in rows} == {"Datos de Lista (CC0)"}
    assert record_of(rows[0])["attribution"] == "Datos de Lista (CC0)"


async def test_dataset_not_downloaded_fails_job(
    admin: Client, plugins: tuple[TransformRegistry, DatasetRegistry]
) -> None:
    reg, datasets = plugins
    _, run = await launch(admin, "dtest.lista.buscar", ("rastro.Person", "Ana"))
    assert await run_transform({**ctx(reg), "datasets": datasets}, run["jobs"][0]["id"]) == "error"
    job = (await admin.get(f"/api/runs/{run['id']}")).json()["jobs"][0]
    assert job["error"] == "el conjunto de datos dtest.lista aún no se ha descargado"


async def test_transform_without_source_has_null_attribution(
    admin: Client, plugins: tuple[TransformRegistry, DatasetRegistry]
) -> None:
    reg, _ = plugins
    with respx.mock() as mock:
        mock.get("https://cuota.example/ejemplo.com").respond(200)
        gid, run = await launch(admin, "dtest.cuota.get", ("rastro.Domain", "ejemplo.com"))
        assert await run_transform(ctx(reg), run["jobs"][0]["id"]) == "done"
    st = await state(admin, gid)
    phrase = next(e for e in st["entities"] if e["type_id"] == "rastro.Phrase")
    assert phrase["provenance"][0]["attribution"] is None
    assert "dataset_generation_at" not in phrase["provenance"][0]["parameters"]


def test_report_attributions_one_per_source() -> None:
    prov = {
        "1": {"source_name": "BOE", "attribution": "Fuente: BOE"},
        "2": {"source_name": "BOE", "attribution": None},
        "3": {"source_name": "DNS", "attribution": None},
        "4": {"source_name": "", "attribution": "x"},
    }
    assert attributions_of(prov) == [
        {"source": "BOE", "text": "Fuente: BOE"},
        {"source": "DNS", "text": ""},
    ]
