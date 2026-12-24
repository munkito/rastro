"""Un job de transform que estaba en marcha cuando se purgó el caso (F8-03) no deja datos después
de la purga (pistas del escaneo de F8):

- sin resultados no pasa por `submit_ops`, así que nada comprobaba la purga y la fila de caché
  (con las URL consultadas, que pueden llevar el valor) se guardaba tras ella;
- el texto de su error (que puede llevar el valor de entrada) se escribía después del tachado de
  `purge_extra` y `GET /api/runs/{id}` lo seguía devolviendo.
"""

import uuid
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.transforms import cache
from rastro_api.core.transforms.registry import TransformRegistry
from rastro_api.db.base import get_engine
from rastro_api.db.transform_models import TransformCache, TransformJob
from rastro_worker import execute
from rastro_worker.execute import JobFailed, run_transform
from tests.conftest import Client
from tests.machine_run_fixtures import case_of
from tests.retention_support import mark_purged
from tests.test_worker_execute import ctx, launch

pytest_plugins = ["tests.machine_run_fixtures"]


async def _cache_rows(case_id: str) -> int:
    async with AsyncSession(get_engine()) as db:
        where = TransformCache.case_id == uuid.UUID(case_id)
        return int(await db.scalar(select(func.count()).select_from(TransformCache).where(where)))


async def test_empty_result_after_purge_leaves_no_cache(
    admin: Client, reg: TransformRegistry, monkeypatch: pytest.MonkeyPatch
) -> None:
    gid, run = await launch(admin, "demo.x.any", ("rastro.Domain", "a.com"))
    case_id = await case_of(gid)
    real = cache.put

    async def put_then_purge(*a: Any, **kw: Any) -> None:
        await real(*a, **kw)
        await mark_purged(case_id)  # la purga se confirma mientras el job termina

    monkeypatch.setattr(execute.cache, "put", put_then_purge)
    job_id = run["jobs"][0]["id"]
    assert await run_transform(ctx(reg), job_id) == "error"
    assert await _cache_rows(case_id) == 0
    async with AsyncSession(get_engine()) as db:
        job = await db.get(TransformJob, uuid.UUID(job_id))
        assert job is not None and job.error_code == "case_purged"


async def test_empty_result_without_purge_still_caches(
    admin: Client, reg: TransformRegistry
) -> None:
    gid, run = await launch(admin, "demo.x.any", ("rastro.Domain", "b.com"))
    assert await run_transform(ctx(reg), run["jobs"][0]["id"]) == "done"
    assert await _cache_rows(await case_of(gid)) == 1


async def test_error_written_after_purge_is_redacted(
    admin: Client, reg: TransformRegistry, monkeypatch: pytest.MonkeyPatch
) -> None:
    gid, run = await launch(admin, "demo.x.any", ("rastro.Domain", "c.com"))
    case_id = await case_of(gid)

    async def fail_after_purge(*a: Any, **kw: Any) -> Any:
        await mark_purged(case_id)
        raise JobFailed("la fuente no conoce el 600123456")

    monkeypatch.setattr(execute, "_run_spec", fail_after_purge)
    assert await run_transform(ctx(reg), run["jobs"][0]["id"]) == "error"
    got = (await admin.get(f"/api/runs/{run['id']}")).json()
    assert got["jobs"][0]["error"] == "[redacted]"
    assert "600123456" not in str(got)


async def test_error_without_purge_is_kept(
    admin: Client, reg: TransformRegistry, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, run = await launch(admin, "demo.x.any", ("rastro.Domain", "d.com"))

    async def fail(*a: Any, **kw: Any) -> Any:
        raise JobFailed("la fuente no responde")

    monkeypatch.setattr(execute, "_run_spec", fail)
    assert await run_transform(ctx(reg), run["jobs"][0]["id"]) == "error"
    got = (await admin.get(f"/api/runs/{run['id']}")).json()
    assert got["jobs"][0]["error"] == "la fuente no responde"
