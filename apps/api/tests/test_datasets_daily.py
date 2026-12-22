"""Modo `daily` (F6b-1 D2): un día por partición, relleno por tandas, días vacíos y fallidos, purga
fuera de la ventana; y el barrido del worker (`datasets_tick`)."""

from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.datasets import refresh as refresh_mod
from rastro_api.core.datasets.refresh import refresh
from rastro_api.core.datasets.registry import DatasetRegistry
from rastro_api.db.base import get_engine
from rastro_api.db.dataset_models import Dataset, DatasetPartition, DatasetRecordRow
from rastro_api.settings import get_settings
from rastro_worker import datasets_tick
from rastro_worker.datasets_job import INTERRUPTED, fail_running_datasets
from tests.dataset_fixtures import deps, registry_in, wipe_datasets

NOW = datetime(2026, 12, 22, 12, tzinfo=UTC)
TODAY = NOW.date()


@pytest.fixture(autouse=True)
async def _wipe(clean: None) -> AsyncIterator[None]:
    await wipe_datasets()
    yield


@pytest.fixture
async def registry(tmp_path: Path) -> DatasetRegistry:
    reg = registry_in(tmp_path / "plugins")
    async with AsyncSession(get_engine()) as db:
        await reg.sync_rows(db)
        row = await db.get(Dataset, "dtest.dias")
        assert row is not None
        row.enabled = True
        await db.commit()
    return reg


def _site(empty: set[date], broken: set[date] = frozenset()) -> Any:  # type: ignore[assignment]
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.startswith("/index/"):
            day = date.fromisoformat(path.rsplit("/", 1)[1])
            if day in broken:
                return httpx.Response(500)
            if day in empty:
                return httpx.Response(200, content=b"")
            return httpx.Response(200, content=f"https://dias.example/d/{day}.csv".encode())
        day = path.rsplit("/", 1)[1].removesuffix(".csv")
        return httpx.Response(200, content=f"{day}-1;Acto {day};other;\n".encode())

    return handler


async def _parts() -> dict[str, str]:
    async with AsyncSession(get_engine()) as db:
        rows = (await db.execute(select(DatasetPartition.partition, DatasetPartition.status))).all()
    return dict(rows)  # type: ignore[arg-type]


async def test_daily_loads_one_partition_per_day(registry: DatasetRegistry, tmp_path: Path) -> None:
    yesterday = TODAY - timedelta(days=1)
    with respx.mock() as mock:
        mock.route(host="dias.example").mock(side_effect=_site({yesterday}))
        out = await refresh(deps(registry, tmp_path), "dtest.dias", package_on=True, now=NOW)
    assert out.status == "ok" and not out.more
    parts = await _parts()
    assert parts == {
        TODAY.isoformat(): "ok",
        yesterday.isoformat(): "empty",
        (TODAY - timedelta(days=2)).isoformat(): "ok",
    }
    async with AsyncSession(get_engine()) as db:
        row = await db.get(Dataset, "dtest.dias")
        assert row is not None and row.records == 2 and row.generation == 1
        recs = (await db.scalars(select(DatasetRecordRow))).all()
    assert {r.partition for r in recs} == {
        TODAY.isoformat(),
        (TODAY - timedelta(days=2)).isoformat(),
    }


async def test_daily_failed_day_marks_error_but_keeps_others(
    registry: DatasetRegistry, tmp_path: Path
) -> None:
    bad = TODAY - timedelta(days=1)
    with respx.mock() as mock:
        mock.route(host="dias.example").mock(side_effect=_site(set(), {bad}))
        out = await refresh(deps(registry, tmp_path), "dtest.dias", package_on=True, now=NOW)
    assert out.status == "failed"
    assert (await _parts())[bad.isoformat()] == "failed"
    async with AsyncSession(get_engine()) as db:
        row = await db.get(Dataset, "dtest.dias")
        assert row is not None and row.records == 2 and bad.isoformat() in (row.last_error or "")


async def test_daily_backfill_in_batches_and_purge(
    registry: DatasetRegistry, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(refresh_mod, "DAILY_BATCH", 2)
    with respx.mock() as mock:
        mock.route(host="dias.example").mock(side_effect=_site(set()))
        first = await refresh(deps(registry, tmp_path), "dtest.dias", package_on=True, now=NOW)
        assert first.more is True and len(await _parts()) == 2
        second = await refresh(deps(registry, tmp_path), "dtest.dias", package_on=True, now=NOW)
        assert second.more is False and len(await _parts()) == 3
        later = NOW + timedelta(days=2)  # la ventana de 3 días avanza: el día más viejo sale
        await refresh(deps(registry, tmp_path), "dtest.dias", package_on=True, now=later)
        await refresh(deps(registry, tmp_path), "dtest.dias", package_on=True, now=later)
    parts = await _parts()
    assert min(parts) == (later.date() - timedelta(days=2)).isoformat()
    async with AsyncSession(get_engine()) as db:
        recs = (await db.scalars(select(DatasetRecordRow.partition))).all()
    assert set(recs) == set(parts)


async def test_tick_queues_due_and_on_only(
    registry: DatasetRegistry, monkeypatch: pytest.MonkeyPatch
) -> None:
    queued: list[tuple[Any, ...]] = []

    class Redis:
        async def enqueue_job(self, *args: Any, **kw: Any) -> object:
            queued.append((*args, kw["_job_id"]))
            return object()

    ctx = {"datasets": registry, "redis": Redis()}
    assert await datasets_tick.datasets_tick(ctx) == 3
    assert {q[1] for q in queued} == {"dtest.lista", "dtest.contacto", "dtest.dias"}
    assert {q[-1] for q in queued} == {f"dataset:{q[1]}" for q in queued}
    async with AsyncSession(get_engine()) as db:
        for row in (await db.scalars(select(Dataset))).all():
            row.next_refresh_at = datetime.now(UTC) + timedelta(hours=1)
        row = await db.get(Dataset, "dtest.lista")
        assert row is not None
        row.next_refresh_at = datetime.now(UTC) - timedelta(seconds=1)
        dias = await db.get(Dataset, "dtest.dias")
        assert dias is not None
        dias.enabled, dias.next_refresh_at = False, None
        await db.commit()
    queued.clear()
    assert await datasets_tick.datasets_tick(ctx) == 1
    assert [q[1] for q in queued] == ["dtest.lista"]
    monkeypatch.setattr(get_settings(), "datasets_enabled", False)
    assert await datasets_tick.datasets_tick(ctx) == -1


async def test_running_datasets_fail_on_worker_start(registry: DatasetRegistry) -> None:
    async with AsyncSession(get_engine()) as db:
        row = await db.get(Dataset, "dtest.lista")
        assert row is not None
        row.status = "running"
        await db.commit()
    assert await fail_running_datasets() == 1
    async with AsyncSession(get_engine()) as db:
        row = await db.get(Dataset, "dtest.lista")
        assert row is not None and row.status == "failed" and row.last_error == INTERRUPTED
