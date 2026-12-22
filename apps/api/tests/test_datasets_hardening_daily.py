"""Escaneo de seguridad del 22/12/2026 (F6b-1), modo `daily`: los ficheros de cada día se borran
al cargarlo y hay tope de bytes por día y por job (F2); `urls_for_day` corre en un proceso hijo
con límites y el índice del día tiene su propio tope (F4/F16); tras un reinicio, el conjunto
interrumpido no se reintenta enseguida (F2/F4/F5)."""

from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.datasets import daily, day_child, fetch
from rastro_api.core.datasets.refresh import refresh
from rastro_api.core.datasets.registry import DatasetRegistry
from rastro_api.db.base import get_engine
from rastro_api.db.dataset_models import Dataset, DatasetPartition
from rastro_api.settings import get_settings
from rastro_worker.datasets_job import deps_from, fail_running_datasets
from tests.dataset_fixtures import PARSER, deps, registry_in, wipe_datasets

NOW = datetime(2026, 12, 22, 12, tzinfo=UTC)
TODAY = NOW.date()

HOSTILE_DAY = """
async def urls_for_day(day, fetch):
    body = await fetch("https://dias.example/index/" + day.isoformat())
    if body.startswith(b"OOM"):
        blob = bytearray(2 * 1024 ** 3)
        blob[-1] = 1
        return [str(len(blob))]
    if body.startswith(b"PID"):
        import os
        return ["https://dias.example/d/pid-" + str(os.getpid()) + ".csv"]
    if body.startswith(b"RAISE"):
        raise ValueError("valor secreto 12345")
    return [u for u in body.decode().split() if u]
"""


@pytest.fixture(autouse=True)
async def _wipe(clean: None) -> AsyncIterator[None]:
    await wipe_datasets()
    yield


@pytest.fixture
async def registry(tmp_path: Path) -> DatasetRegistry:
    reg = registry_in(tmp_path / "plugins")
    (tmp_path / "plugins" / "dtest" / "datasets" / "dias.py").write_text(HOSTILE_DAY + PARSER)
    async with AsyncSession(get_engine()) as db:
        await reg.sync_rows(db)
        row = await db.get(Dataset, "dtest.dias")
        assert row is not None
        row.enabled = True
        await db.commit()
    return reg


def _site(index: dict[date, bytes] | None = None, files: int = 1, size: int = 0) -> Any:
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.startswith("/index/"):
            day = date.fromisoformat(path.rsplit("/", 1)[1])
            if index and day in index:
                return httpx.Response(200, content=index[day])
            urls = [f"https://dias.example/d/{day}-{i}.csv" for i in range(files)]
            return httpx.Response(200, content=" ".join(urls).encode())
        name = path.rsplit("/", 1)[1].removesuffix(".csv")
        line = f"{name};Acto {name};other;\n"
        return httpx.Response(200, content=(line + "\n" * max(0, size - len(line))).encode())

    return handler


async def _parts() -> dict[str, tuple[str, str | None]]:
    async with AsyncSession(get_engine()) as db:
        rows = (
            await db.execute(
                select(DatasetPartition.partition, DatasetPartition.status, DatasetPartition.error)
            )
        ).all()
    return {p: (s, e) for p, s, e in rows}


async def _run(registry: DatasetRegistry, tmp: Path, handler: Any) -> Any:
    with respx.mock() as mock:
        mock.route(host="dias.example").mock(side_effect=handler)
        return await refresh(deps(registry, tmp), "dtest.dias", package_on=True, now=NOW)


# ------------------------------------------------------------------ F2


async def test_each_day_files_are_deleted_before_the_next_day(
    registry: DatasetRegistry, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = fetch.download
    seen: list[tuple[str, set[str]]] = []

    async def spy(client: Any, url: str, hosts: Any, dest: Path, **kw: Any) -> Any:
        seen.append((dest.name, {p.name for p in dest.parent.iterdir()}))
        return await real(client, url, hosts, dest, **kw)

    monkeypatch.setattr(fetch, "download", spy)
    out = await _run(registry, tmp_path, _site(files=2))
    assert out.status == "ok" and len(seen) == 6
    for name, present in seen:
        day = name.rsplit("-", 1)[0]
        downloaded = {p for p in present if p[:10].count("-") == 2 and p[0].isdigit()}
        assert all(p.startswith(day) for p in downloaded), (name, present)


async def test_a_day_over_its_byte_cap_fails(registry: DatasetRegistry, tmp_path: Path) -> None:
    # tope del conjunto de prueba: 4096 bytes; dos ficheros de 3000 en el mismo día pasan
    out = await _run(registry, tmp_path, _site(files=2, size=3000))
    assert out.status == "failed"
    parts = await _parts()
    assert parts[TODAY.isoformat()][0] == "failed"
    assert "tope" in (parts[TODAY.isoformat()][1] or "")


async def test_job_byte_budget_defers_the_rest(
    registry: DatasetRegistry, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(daily, "JOB_BUDGET_FACTOR", 1)  # 4096 bytes por job
    out = await _run(registry, tmp_path, _site(files=1, size=3000))
    assert out.status == "ok" and out.more is True  # el resto, en el job siguiente
    assert {s for s, _ in (await _parts()).values()} == {"ok"}
    assert len(await _parts()) == 2


async def test_tmp_root_comes_from_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "dataset_tmp_dir", "/var/lib/rastro-tmp")
    assert deps_from({"datasets": None}).tmp_root == "/var/lib/rastro-tmp"
    monkeypatch.setattr(get_settings(), "dataset_tmp_dir", "")
    assert deps_from({"datasets": None}).tmp_root is None


# ------------------------------------------------------------------ F4 / F16


async def test_urls_for_day_runs_in_a_child_process(
    registry: DatasetRegistry, tmp_path: Path
) -> None:
    import os

    out = await _run(registry, tmp_path, _site({d: b"PID" for d in (TODAY,)}))
    assert out.status in ("ok", "failed")
    async with AsyncSession(get_engine()) as db:
        from rastro_api.db.dataset_models import DatasetRecordRow

        keys = set((await db.scalars(select(DatasetRecordRow.key))).all())
    pid_keys = {k for k in keys if k.startswith("pid-")}
    assert pid_keys and f"pid-{os.getpid()}" not in pid_keys


async def test_urls_for_day_memory_hog_fails_only_that_day(
    registry: DatasetRegistry, tmp_path: Path
) -> None:
    out = await _run(registry, tmp_path, _site({TODAY: b"OOM"}))
    assert out.status == "failed"
    parts = await _parts()
    status, error = parts[TODAY.isoformat()]
    assert status == "failed" and "memoria" in (error or "")
    assert parts[(TODAY - timedelta(days=1)).isoformat()][0] == "ok"


async def test_urls_for_day_error_does_not_leak_its_message(
    registry: DatasetRegistry, tmp_path: Path
) -> None:
    await _run(registry, tmp_path, _site({TODAY: b"RAISE"}))
    status, error = (await _parts())[TODAY.isoformat()]
    assert status == "failed" and "ValueError" in (error or "")
    assert "12345" not in (error or "")


async def test_day_index_has_its_own_small_cap(
    registry: DatasetRegistry, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(day_child, "INDEX_MAX_BYTES", 64)
    big = b"https://dias.example/d/x.csv " * 10  # 280 bytes, por debajo del tope del conjunto
    await _run(registry, tmp_path, _site({TODAY: big}))
    status, error = (await _parts())[TODAY.isoformat()]
    assert status == "failed" and "tope" in (error or "")


async def test_urls_for_day_result_is_capped(
    registry: DatasetRegistry, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[str] = []
    real = fetch.download

    async def spy(client: Any, url: str, *a: Any, **kw: Any) -> Any:
        asked.append(url)
        return await real(client, url, *a, **kw)

    monkeypatch.setattr(fetch, "download", spy)
    many = " ".join(f"https://dias.example/d/m{i}.csv" for i in range(200)).encode()
    await _run(registry, tmp_path, _site({TODAY: many}))
    assert len([u for u in asked if "/d/m" in u]) <= day_child.MAX_URLS


# ------------------------------------------------------------------ reinicio


async def test_interrupted_dataset_is_not_retried_at_once(registry: DatasetRegistry) -> None:
    async with AsyncSession(get_engine()) as db:
        row = await db.get(Dataset, "dtest.dias")
        assert row is not None
        row.status, row.next_refresh_at = "running", datetime.now(UTC) - timedelta(days=1)
        await db.commit()
    assert await fail_running_datasets() == 1
    async with AsyncSession(get_engine()) as db:
        row = await db.get(Dataset, "dtest.dias")
        assert row is not None and row.status == "failed"
        assert row.next_refresh_at is not None
        assert row.next_refresh_at > datetime.now(UTC) + timedelta(minutes=30)
