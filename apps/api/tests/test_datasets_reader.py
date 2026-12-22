"""`ctx.datasets` sobre PostgreSQL (F6b-1 D2): búsqueda con pg_trgm igual que el lector falso del
SDK, `get`, `status`, conjuntos no declarados o apagados, y un transform que lee de verdad."""

from collections.abc import AsyncIterator
from pathlib import Path

import pytest
import respx
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.datasets.reader import DbDatasets
from rastro_api.core.datasets.refresh import refresh
from rastro_api.core.datasets.registry import DatasetRegistry
from rastro_api.db.base import get_engine
from rastro_api.db.dataset_models import Dataset
from rastro_sdk import InEntity
from rastro_sdk.datasets import DatasetAccessError, DatasetNotReady, name_score
from rastro_sdk.loader import load_manifest
from rastro_sdk.transforms_loader import load_transforms
from rastro_worker.context import WorkerContext
from rastro_worker.transform_sources import dataset_parameters, datasets_for
from tests.dataset_fixtures import CSV, URL, deps, registry_in, wipe_datasets

BODY = CSV + "a3;ANA PEREZ GARCIA;organization;\na4;Juan Pérez Gómez;person;Иван Петров\n"


@pytest.fixture(autouse=True)
async def _wipe(clean: None) -> AsyncIterator[None]:
    await wipe_datasets()
    yield


@pytest.fixture
def registry(tmp_path: Path) -> DatasetRegistry:
    return registry_in(tmp_path / "plugins")


@pytest.fixture
async def loaded(registry: DatasetRegistry, tmp_path: Path) -> DbDatasets:
    with respx.mock() as mock:
        mock.get(URL).respond(200, content=BODY.encode())
        out = await refresh(deps(registry, tmp_path), "dtest.lista", package_on=True)
    assert out.status == "ok"
    return DbDatasets(get_engine(), registry, ["dtest.lista"], ["dtest.lista"])


async def test_search_matches_reordered_name(loaded: DbDatasets) -> None:
    hits = await loaded.search("dtest.lista", "Ana Perez Garcia")
    assert [(h.key, h.score) for h in hits[:2]] == [("a1", 100), ("a3", 100)]
    assert hits[0].kind == "person" and hits[0].aliases == ("Ana P. García",)
    assert hits[0].generation_at is not None


async def test_kind_filter(loaded: DbDatasets) -> None:
    hits = await loaded.search("dtest.lista", "Pérez García, Ana", kind="organization")
    assert [h.key for h in hits] == ["a3"]


@pytest.mark.parametrize("query", ["Ana Garcia", "Juan Perez", "Ana P Garcia", "Иван Петров"])
async def test_scores_equal_sdk_formula(loaded: DbDatasets, query: str) -> None:
    hits = await loaded.search("dtest.lista", query, min_score=0, limit=100)
    names = {
        "a1": ["Pérez García, Ana", "Ana P. García"],
        "a2": ["ACME Holdings SL"],
        "a3": ["ANA PEREZ GARCIA"],
        "a4": ["Juan Pérez Gómez", "Иван Петров"],
    }
    for h in hits:
        assert h.score == name_score(query, names[h.key]), h.key


async def test_min_score_threshold(loaded: DbDatasets) -> None:
    assert await loaded.search("dtest.lista", "Juan Perez Gomez", min_score=100)
    assert await loaded.search("dtest.lista", "Juan Peres Gomes", min_score=95) == []
    assert await loaded.search("dtest.lista", "   ,,, ") == []
    with pytest.raises(ValueError):
        await loaded.search("dtest.lista", "x", limit=0)


async def test_get_and_status(loaded: DbDatasets) -> None:
    rec = await loaded.get("dtest.lista", "a2")
    assert rec is not None and rec.name == "ACME Holdings SL" and rec.data["key"] == "a2"
    assert await loaded.get("dtest.lista", "nada") is None
    st = await loaded.status("dtest.lista")
    assert st.ready and st.records == 4 and st.status == "idle" and not st.stale
    assert "dtest.lista" in loaded.read_at
    assert "dataset_generation_at" in dataset_parameters(loaded)


async def test_not_downloaded_yet(registry: DatasetRegistry) -> None:
    reader = DbDatasets(get_engine(), registry, ["dtest.lista"], ["dtest.lista"])
    with pytest.raises(DatasetNotReady, match="aún no se ha descargado"):
        await reader.search("dtest.lista", "x")
    st = await reader.status("dtest.lista")
    assert not st.ready


async def test_undeclared_or_off_dataset(loaded: DbDatasets, registry: DatasetRegistry) -> None:
    other = DbDatasets(get_engine(), registry, ["dtest.contacto"], ["dtest.contacto"])
    with pytest.raises(DatasetAccessError):
        await other.search("dtest.lista", "Ana")
    off = DbDatasets(get_engine(), registry, ["dtest.lista"], [])
    with pytest.raises(DatasetAccessError, match="desactivado"):
        await off.get("dtest.lista", "a1")


async def test_transform_reads_through_worker_context(
    loaded: DbDatasets, registry: DatasetRegistry, tmp_path: Path
) -> None:
    pkg = load_manifest(tmp_path / "plugins" / "dtest")
    spec = next(s for s in load_transforms(pkg) if s.id == "dtest.lista.buscar")
    async with AsyncSession(get_engine()) as db:
        reader = await datasets_for(db, registry, spec)

    async def publish(_: dict[str, object]) -> None:
        return None

    wctx = WorkerContext(
        limit=10, settings={}, api_key=None, http=None, keep_evidence=False,
        publish=publish, job_id="j", datasets=reader, contact_email=None,
    )  # fmt: skip
    out = await spec.func(InEntity("rastro.Person", "Ana Pérez García", {}, "e1"), wctx)
    assert {o.value for o in out} >= {"Pérez García, Ana (100)", "ANA PEREZ GARCIA (100)"}
    # con el paquete apagado (interruptor propio no aplica: lista viene encendida) no se lee
    async with AsyncSession(get_engine()) as db:
        row = await db.get(Dataset, "dtest.lista")
        assert row is not None
        row.enabled = False
        await db.commit()
        reader = await datasets_for(db, registry, spec)
    with pytest.raises(DatasetAccessError):
        await reader.search("dtest.lista", "Ana")
