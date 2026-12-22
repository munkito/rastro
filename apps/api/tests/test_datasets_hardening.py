"""Escaneo de seguridad del 22/12/2026 (F6b-1): una actualización cancelada no deja el conjunto
«en curso» (F1), el barrido falla las reservas colgadas (F1), la espera del semáforo tiene tope
(F1), los nombres se normalizan en el hijo (F5) y ninguna generación queda huérfana (F8)."""

import asyncio
import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
import respx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.datasets import fetch, load
from rastro_api.core.datasets.refresh import TOTAL_TIMEOUT, refresh
from rastro_api.core.datasets.registry import DatasetRegistry
from rastro_api.db.base import get_engine
from rastro_api.db.dataset_models import Dataset, DatasetName, DatasetRecordRow
from rastro_worker import datasets_job, datasets_tick
from tests.dataset_fixtures import CSV, URL, deps, registry_in, wipe_datasets


@pytest.fixture(autouse=True)
async def _wipe(clean: None) -> AsyncIterator[None]:
    await wipe_datasets()
    yield


@pytest.fixture
async def registry(tmp_path: Path) -> DatasetRegistry:
    reg = registry_in(tmp_path / "plugins")
    async with AsyncSession(get_engine()) as db:
        await reg.sync_rows(db)
        await db.commit()
    return reg


async def _row(dataset_id: str = "dtest.lista") -> Dataset:
    async with AsyncSession(get_engine()) as db:
        row = await db.get(Dataset, dataset_id)
        assert row is not None
        return row


async def _set(dataset_id: str = "dtest.lista", **values: object) -> None:
    async with AsyncSession(get_engine()) as db:
        row = await db.get(Dataset, dataset_id)
        assert row is not None
        for k, v in values.items():
            setattr(row, k, v)
        await db.commit()


async def _until(cond: Any, seconds: float = 10.0) -> None:
    for _ in range(int(seconds * 20)):
        if await cond():
            return
        await asyncio.sleep(0.05)
    raise AssertionError("no llegó a cumplirse")


async def _refresh(registry: DatasetRegistry, tmp: Path, body: str = CSV) -> str:
    with respx.mock() as mock:
        mock.get(URL).respond(200, content=body.encode())
        out = await refresh(deps(registry, tmp), "dtest.lista", package_on=True)
    return out.status


async def _gens(dataset_id: str = "dtest.lista") -> set[int]:
    async with AsyncSession(get_engine()) as db:
        recs = set(
            (
                await db.scalars(
                    select(DatasetRecordRow.generation).where(
                        DatasetRecordRow.dataset_id == dataset_id
                    )
                )
            ).all()
        )
        names = set(
            (
                await db.scalars(
                    select(DatasetName.generation).where(DatasetName.dataset_id == dataset_id)
                )
            ).all()
        )
    return recs | names


# ------------------------------------------------------------------ F1


async def test_cancelled_refresh_releases_the_claim(
    registry: DatasetRegistry, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    started = asyncio.Event()

    async def slow(*args: Any, **kw: Any) -> Any:
        started.set()
        await asyncio.sleep(3600)

    monkeypatch.setattr(fetch, "download", slow)
    task = asyncio.create_task(refresh(deps(registry, tmp_path), "dtest.lista", package_on=True))
    await asyncio.wait_for(started.wait(), 10)
    assert (await _row()).status == "running"
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    async def released() -> bool:
        return (await _row()).status != "running"

    await _until(released)
    row = await _row()
    assert row.status == "failed" and row.started_at is None
    assert "cancel" in (row.last_error or "")
    assert row.next_refresh_at is not None and row.next_refresh_at > datetime.now(UTC)


async def test_cancel_after_success_still_releases(
    registry: DatasetRegistry, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Una cancelación que llega mientras se libera la reserva no la deja a medias."""
    from rastro_api.core.datasets import refresh as refresh_mod

    real = refresh_mod._release_now
    entered = asyncio.Event()

    async def slow_release(*args: Any, **kw: Any) -> None:
        entered.set()
        await asyncio.sleep(0.3)
        await real(*args, **kw)

    monkeypatch.setattr(refresh_mod, "_release_now", slow_release)
    with respx.mock() as mock:
        mock.get(URL).respond(200, content=CSV.encode())
        task = asyncio.create_task(
            refresh(deps(registry, tmp_path), "dtest.lista", package_on=True)
        )
        await asyncio.wait_for(entered.wait(), 30)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    async def released() -> bool:
        return (await _row()).status != "running"

    await _until(released)


def _ctx(registry: DatasetRegistry, queued: list[str]) -> dict[str, Any]:
    class Redis:
        async def enqueue_job(self, name: str, dataset_id: str, *a: Any, **kw: Any) -> object:
            queued.append(dataset_id)
            return object()

    return {"datasets": registry, "redis": Redis()}


async def test_tick_fails_claims_stuck_past_the_total_timeout(registry: DatasetRegistry) -> None:
    now = datetime.now(UTC)
    later = now + timedelta(hours=1, minutes=1)
    await _set("dtest.lista", status="running", started_at=now - timedelta(hours=2))
    await _set("dtest.contacto", status="running", started_at=now - timedelta(seconds=30))
    await _set("dtest.lista", next_refresh_at=now - timedelta(hours=3))
    queued: list[str] = []
    await datasets_tick.datasets_tick(_ctx(registry, queued))
    stuck = await _row("dtest.lista")
    assert stuck.status == "failed" and stuck.started_at is None
    assert "plazo" in (stuck.last_error or "")
    assert stuck.next_refresh_at is not None and now < stuck.next_refresh_at <= later
    assert "dtest.lista" not in queued  # no se reintenta en el mismo barrido
    assert (await _row("dtest.contacto")).status == "running"  # una en curso de verdad, intacta


def test_stuck_threshold_is_past_the_total_timeout() -> None:
    assert datasets_tick.STUCK_AFTER.total_seconds() > TOTAL_TIMEOUT


async def test_semaphore_wait_is_bounded(
    registry: DatasetRegistry, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(datasets_job, "SLOT_WAIT", 0.2)
    called: list[str] = []

    async def fake_refresh(*a: Any, **kw: Any) -> Any:
        called.append("x")
        raise AssertionError("no debe llegar")

    monkeypatch.setattr(datasets_job, "refresh", fake_refresh)
    async with datasets_job._ONE_AT_A_TIME:
        out = await asyncio.wait_for(
            datasets_job.refresh_dataset({"datasets": registry}, "dtest.lista"), 5
        )
    assert out == "busy" and not called
    assert (await _row()).status != "running"


def test_refresh_job_timeout_covers_wait_and_total_timeout() -> None:
    from rastro_worker.main import WorkerSettings

    job = next(
        f
        for f in WorkerSettings.functions
        if getattr(f, "name", getattr(f, "__name__", "")) == "refresh_dataset"
    )
    timeout = job.timeout_s  # type: ignore[union-attr]
    assert timeout is not None and timeout > datasets_job.SLOT_WAIT + TOTAL_TIMEOUT


# ------------------------------------------------------------------ F8


async def test_refresh_sweeps_stranded_generations(
    registry: DatasetRegistry, tmp_path: Path
) -> None:
    assert await _refresh(registry, tmp_path) == "ok"
    jsonl = tmp_path / "stray.jsonl"
    jsonl.write_text(
        json.dumps({"key": "s1", "name": "Resto", "_names": ["resto"]}) + "\n", encoding="utf-8"
    )
    for gen in (7, -123):  # una generación vieja y una temporal del modo daily, de cortes
        await load.write_generation(get_engine(), "dtest.lista", gen, jsonl, max_records=10)
    await _set(etag=None)
    assert await _refresh(registry, tmp_path, "z1;Otro;other;\n") == "ok"
    assert await _gens() == {2}


async def test_drop_of_replaced_generation_survives_cancellation(
    registry: DatasetRegistry, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert await _refresh(registry, tmp_path) == "ok"
    real = load.drop_generation
    entered = asyncio.Event()

    async def slow_drop(engine: Any, dataset_id: str, generation: int, *a: Any) -> int:
        if generation == 1:
            entered.set()
            await asyncio.sleep(0.3)
        return await real(engine, dataset_id, generation, *a)

    monkeypatch.setattr(load, "drop_generation", slow_drop)
    await _set(etag=None)
    with respx.mock() as mock:
        mock.get(URL).respond(200, content=b"z1;Otro;other;\n")
        task = asyncio.create_task(
            refresh(deps(registry, tmp_path), "dtest.lista", package_on=True)
        )
        await asyncio.wait_for(entered.wait(), 30)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    async def dropped() -> bool:
        return await _gens() == {2}

    await _until(dropped)


# ------------------------------------------------------------------ F5


async def test_names_are_normalized_in_the_child(
    registry: DatasetRegistry, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(text: str) -> str:
        raise AssertionError("el padre no normaliza nombres")

    monkeypatch.setattr(load, "normalize_name", boom, raising=False)
    assert await _refresh(registry, tmp_path) == "ok"
    async with AsyncSession(get_engine()) as db:
        names = set((await db.scalars(select(DatasetName.name_norm))).all())
    assert "ana garcia perez" in names and "acme holdings sl" in names


async def test_normalized_names_are_capped(registry: DatasetRegistry, tmp_path: Path) -> None:
    hostile = "ﷺ" * 500  # NFKD: 18 caracteres por cada uno
    assert await _refresh(registry, tmp_path, f"h1;{hostile};other;\n") == "ok"
    async with AsyncSession(get_engine()) as db:
        longest = await db.scalar(select(func.max(func.length(DatasetName.name_norm))))
    assert longest is not None and 0 < longest <= load.MAX_NORM


@pytest.mark.parametrize(
    "names",
    [None, "x", [1], ["a" * 5000], ["n"] * 60],
)
async def test_parent_rejects_malformed_child_names(tmp_path: Path, names: object) -> None:
    line: dict[str, object] = {"key": "k", "name": "Nombre"}
    if names is not None:
        line["_names"] = names
    path = tmp_path / "x.jsonl"
    path.write_text(json.dumps(line) + "\n", encoding="utf-8")
    stats = load.LoadStats()
    assert list(load.read_lines(path, stats)) == []
    assert stats.discarded == 1
