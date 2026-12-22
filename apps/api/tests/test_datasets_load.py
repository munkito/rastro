"""Actualización de un conjunto de punta a punta (F6b-1 D2): descarga simulada, hijo, validación,
carga por tandas y cambio de generación. Un fallo nunca toca la generación vigente."""

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
import respx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.datasets import load
from rastro_api.core.datasets.refresh import refresh
from rastro_api.core.datasets.registry import DatasetRegistry
from rastro_api.db.base import get_engine
from rastro_api.db.dataset_models import Dataset, DatasetName, DatasetRecordRow
from tests.dataset_fixtures import CSV, URL, deps, registry_in, wipe_datasets


@pytest.fixture(autouse=True)
async def _wipe(clean: None) -> AsyncIterator[None]:
    await wipe_datasets()
    yield


@pytest.fixture
def registry(tmp_path: Path) -> DatasetRegistry:
    return registry_in(tmp_path / "plugins")


def _listdir(path: Path) -> list[Path]:
    return list(path.iterdir())


async def _row(dataset_id: str = "dtest.lista") -> Dataset:
    async with AsyncSession(get_engine()) as db:
        row = await db.get(Dataset, dataset_id)
        assert row is not None
        return row


async def _count(model: type, dataset_id: str = "dtest.lista") -> int:
    async with AsyncSession(get_engine()) as db:
        return int(
            await db.scalar(
                select(func.count()).select_from(model).where(model.dataset_id == dataset_id)  # type: ignore[attr-defined]
            )
            or 0
        )


async def _set(**values: object) -> None:
    async with AsyncSession(get_engine()) as db:
        row = await db.get(Dataset, "dtest.lista")
        assert row is not None
        for k, v in values.items():
            setattr(row, k, v)
        await db.commit()


async def _refresh(registry: DatasetRegistry, tmp: Path, body: str = CSV, **kw: object) -> str:
    with respx.mock() as mock:
        mock.get(URL).respond(200, content=body.encode(), headers={"ETag": '"v1"'})
        out = await refresh(deps(registry, tmp, **kw), "dtest.lista", package_on=True)
    return out.status


async def test_first_refresh_loads_generation(registry: DatasetRegistry, tmp_path: Path) -> None:
    assert await _refresh(registry, tmp_path) == "ok"
    row = await _row()
    assert (row.generation, row.records, row.status) == (1, 2, "idle")
    assert row.generation_at is not None and row.last_error is None
    assert row.etag == '"v1"' and row.next_refresh_at is not None
    # nombre y alias normalizados, uno por línea
    assert await _count(DatasetName) == 3
    assert not any(p.name.startswith("rastro-ds-") for p in _listdir(tmp_path))  # sin temporales


async def test_second_refresh_swaps_and_drops_old(
    registry: DatasetRegistry, tmp_path: Path
) -> None:
    await _refresh(registry, tmp_path)
    await _set(etag=None)
    assert await _refresh(registry, tmp_path, "z1;Otro;other;\n") == "ok"
    row = await _row()
    assert (row.generation, row.records) == (2, 1)
    async with AsyncSession(get_engine()) as db:
        gens = set((await db.scalars(select(DatasetRecordRow.generation))).all())
    assert gens == {2}


async def test_unchanged_etag_keeps_generation(registry: DatasetRegistry, tmp_path: Path) -> None:
    await _refresh(registry, tmp_path)
    with respx.mock() as mock:
        route = mock.get(URL).respond(304)
        out = await refresh(deps(registry, tmp_path), "dtest.lista", package_on=True)
    assert out.status == "unchanged"
    assert route.calls[0].request.headers["If-None-Match"] == '"v1"'
    assert (await _row()).generation == 1


@pytest.mark.parametrize(
    ("behavior", "message"),
    [("oom", "memoria"), ("raise", "ValueError"), ("loop", "plazo")],
)
async def test_parser_failure_keeps_current_generation(
    registry: DatasetRegistry, tmp_path: Path, behavior: str, message: str
) -> None:
    await _refresh(registry, tmp_path)
    await _set(etag=None, settings={"behavior": behavior})
    assert await _refresh(registry, tmp_path, parse_timeout=3.0) == "failed"
    row = await _row()
    assert row.status == "failed" and message in (row.last_error or "")
    assert (row.generation, row.records) == (1, 2)
    assert await _count(DatasetRecordRow) == 2


async def test_download_failure_keeps_generation(registry: DatasetRegistry, tmp_path: Path) -> None:
    await _refresh(registry, tmp_path)
    await _set(etag=None)
    with respx.mock() as mock:
        mock.get(URL).respond(302, headers={"Location": "https://192.168.1.1/x"})
        out = await refresh(deps(registry, tmp_path), "dtest.lista", package_on=True)
    assert out.status == "failed"
    row = await _row()
    assert "bloqueado" in (row.last_error or "") and row.generation == 1
    assert await _count(DatasetRecordRow) == 2


async def test_too_many_discarded_fails(registry: DatasetRegistry, tmp_path: Path) -> None:
    body = "".join(f"b{i};Malo {i};other;\n" for i in range(3)) + CSV
    await _refresh(registry, tmp_path)  # generación 1 sana
    await _set(etag=None, settings={"behavior": "bad"})
    assert await _refresh(registry, tmp_path, body) == "failed"
    row = await _row()
    assert "más del 1 %" in (row.last_error or "") and row.generation == 1
    assert await _count(DatasetRecordRow) == 2


async def test_few_discarded_records_are_skipped(registry: DatasetRegistry, tmp_path: Path) -> None:
    body = "b0;Grande;other;\n" + "".join(f"k{i};Nombre {i};other;\n" for i in range(99))
    await _set_missing()
    registry2 = registry_in(tmp_path / "otro", max_records=200)
    await _set(settings={"behavior": "big"})
    assert await _refresh(registry2, tmp_path, body) == "ok"
    row = await _row()
    assert row.records == 99


async def _set_missing() -> None:
    from sqlalchemy.dialects.postgresql import insert

    async with AsyncSession(get_engine()) as db:
        await db.execute(
            insert(Dataset).values(id="dtest.lista", package_id="dtest").on_conflict_do_nothing()
        )
        await db.commit()


async def test_more_than_max_records_fails(tmp_path: Path) -> None:
    registry = registry_in(tmp_path / "plugins", max_records=1)
    assert await _refresh(registry, tmp_path) == "failed"
    assert "más de 1 registros" in ((await _row()).last_error or "")
    assert await _count(DatasetRecordRow) == 0


async def test_two_refreshes_at_once_run_one(registry: DatasetRegistry, tmp_path: Path) -> None:
    with respx.mock() as mock:
        mock.get(URL).respond(200, content=CSV.encode())
        d = deps(registry, tmp_path)
        outs = await asyncio.gather(
            refresh(d, "dtest.lista", package_on=True), refresh(d, "dtest.lista", package_on=True)
        )
    assert sorted(o.status for o in outs) == ["busy", "ok"]


async def test_off_package_or_switch_does_not_download(
    registry: DatasetRegistry, tmp_path: Path
) -> None:
    with respx.mock(assert_all_called=False) as mock:
        route = mock.get(URL).respond(200, content=CSV.encode())
        out = await refresh(deps(registry, tmp_path), "dtest.lista", package_on=False)
        assert out.status == "off"
        out = await refresh(
            deps(registry, tmp_path, datasets_on=False), "dtest.lista", package_on=True
        )
        assert out.status == "off"
    assert route.call_count == 0
    assert (await _row()).status == "idle"


async def test_contact_missing_fails_without_request(
    registry: DatasetRegistry, tmp_path: Path
) -> None:
    with respx.mock(assert_all_called=False) as mock:
        route = mock.get("https://sec.example/tickers.csv").respond(200)
        out = await refresh(
            deps(registry, tmp_path, contact_email=None), "dtest.contacto", package_on=True
        )
    assert out.status == "failed" and route.call_count == 0
    assert "RASTRO_CONTACT_EMAIL" in ((await _row("dtest.contacto")).last_error or "")


async def test_reading_during_swap_sees_a_whole_generation(
    registry: DatasetRegistry, tmp_path: Path
) -> None:
    """Lecturas concurrentes con varios cambios de generación: siempre 2 o 3 registros, nunca
    una mezcla ni cero."""
    from rastro_api.core.datasets.reader import DbDatasets

    await _refresh(registry, tmp_path)
    reader = DbDatasets(get_engine(), registry, ["dtest.lista"], ["dtest.lista"])
    seen: list[int] = []
    stop = asyncio.Event()

    async def read() -> None:
        while not stop.is_set():
            hits = await reader.search("dtest.lista", "nombre", min_score=0, limit=100)
            seen.append(len(hits))
            await asyncio.sleep(0)

    task = asyncio.create_task(read())
    bodies = [CSV + "a3;Tercero;other;\n", CSV]
    for body in bodies * 2:
        await _set(etag=None)
        assert await _refresh(registry, tmp_path, body) == "ok"
    stop.set()
    await task
    assert seen and set(seen) <= {2, 3}


async def test_drop_generation_in_batches(
    registry: DatasetRegistry, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _refresh(registry, tmp_path)
    monkeypatch.setattr(load, "DELETE_BATCH", 1)
    assert await load.drop_generation(get_engine(), "dtest.lista", 1) == 2
    assert await _count(DatasetName) == 0
