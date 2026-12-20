"""F6 (auditoría): cola de jobs acotada (F13, F24, F38, F39)."""

from collections.abc import Iterator
from pathlib import Path

import pytest

from rastro_api.main import app
from tests.conftest import Client, MakeClient
from tests.test_transforms_runs_api import graph_with, start
from tests.transform_fixtures import demo_registry


@pytest.fixture(autouse=True)
def demo(tmp_path: Path) -> Iterator[None]:
    old = app.state.transforms
    app.state.transforms = demo_registry(tmp_path)
    yield
    app.state.transforms = old


async def _queued() -> int:
    return int(await app.state.redis.zcard("arq:queue"))


async def _start_two(admin: Client) -> tuple[str, str, str, list[str]]:
    case_id, gid, ids = await graph_with(
        admin, ("rastro.DNSName", "a.ejemplo.com"), ("rastro.DNSName", "b.ejemplo.com")
    )
    run = (await start(admin, gid, "demo.x.dns_to_ip", ids)).json()
    return case_id, gid, run["id"], [j["id"] for j in run["jobs"]]


async def test_f6sec_f13_cancelar_quita_los_jobs_de_la_cola_de_arq(admin: Client) -> None:
    _, _, run_id, job_ids = await _start_two(admin)
    assert await _queued() == 2
    assert (await admin.post(f"/api/runs/{run_id}/cancel")).status_code == 202
    assert await _queued() == 0
    for jid in job_ids:
        assert not await app.state.redis.exists(f"arq:job:tj:{jid}")


async def test_f6sec_f24_borrar_el_grafo_quita_sus_jobs_de_la_cola(admin: Client) -> None:
    _, gid, _, job_ids = await _start_two(admin)
    assert await _queued() == 2
    assert (await admin.delete(f"/api/graphs/{gid}")).status_code == 204
    assert await _queued() == 0
    for jid in job_ids:
        assert not await app.state.redis.exists(f"arq:job:tj:{jid}")


async def test_f6sec_f24_borrar_el_caso_quita_los_jobs_de_la_cola(admin: Client) -> None:
    cid, _, _, _ = await _start_two(admin)
    name = next(c["name"] for c in (await admin.get("/api/cases")).json() if c["id"] == cid)
    assert await _queued() == 2
    r = await admin.delete(f"/api/cases/{cid}", params={"confirm": name})
    assert r.status_code == 204
    assert await _queued() == 0


# --- F38: reparto justo del worker ---------------------------------------------------------


async def test_f6sec_f38_un_usuario_por_encima_de_su_parte_se_reencola(
    admin: Client, make_user: MakeClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from arq import Retry
    from sqlalchemy import update
    from sqlalchemy.ext.asyncio import AsyncSession

    from rastro_api.db.base import get_engine
    from rastro_api.db.transform_models import TransformJob
    from rastro_worker import fair_share
    from rastro_worker.execute import run_transform
    from tests.test_worker_execute import ctx

    monkeypatch.setattr(fair_share, "MAX_RUNNING_PER_USER", 1)
    reg = app.state.transforms
    ana = await make_user("anaf38")
    _, gid, ids = await graph_with(
        ana, ("rastro.DNSName", "a.ejemplo.com"), ("rastro.DNSName", "b.ejemplo.com")
    )
    run = (await start(ana, gid, "demo.x.dns_to_ip", ids)).json()
    j1, j2 = (j["id"] for j in run["jobs"])
    # el primero ocupa ya su parte del worker
    async with AsyncSession(get_engine()) as db:
        await db.execute(
            update(TransformJob)
            .where(TransformJob.id == j1)
            .values(status="running", started_at=fair_share.now())
        )
        await db.commit()
    with pytest.raises(Retry):
        await run_transform(ctx(reg), j2)
    got = (await ana.get(f"/api/runs/{run['id']}")).json()
    assert {j["id"]: j["status"] for j in got["jobs"]}[j2] == "queued"  # sigue en cola
    # otro usuario no se ve afectado
    _, gid2, ids2 = await graph_with(admin, ("rastro.DNSName", "otro.ejemplo.com"))
    run2 = (await start(admin, gid2, "demo.x.dns_to_ip", ids2)).json()
    assert await run_transform(ctx(reg), run2["jobs"][0]["id"]) == "done"
    # al acabar el primero, el segundo corre
    async with AsyncSession(get_engine()) as db:
        await db.execute(update(TransformJob).where(TransformJob.id == j1).values(status="done"))
        await db.commit()
    assert await run_transform(ctx(reg), j2) == "done"


async def test_f6sec_f38_un_job_en_curso_viejo_no_cuenta(
    admin: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import update
    from sqlalchemy.ext.asyncio import AsyncSession

    from rastro_api.db.base import get_engine
    from rastro_api.db.transform_models import TransformJob
    from rastro_worker import fair_share
    from rastro_worker.execute import run_transform
    from tests.test_worker_execute import ctx

    monkeypatch.setattr(fair_share, "MAX_RUNNING_PER_USER", 1)
    _, gid, ids = await graph_with(
        admin, ("rastro.DNSName", "a.ejemplo.com"), ("rastro.DNSName", "b.ejemplo.com")
    )
    run = (await start(admin, gid, "demo.x.dns_to_ip", ids)).json()
    j1, j2 = (j["id"] for j in run["jobs"])
    async with AsyncSession(get_engine()) as db:  # un worker caído lo dejó «en curso» hace horas
        await db.execute(
            update(TransformJob)
            .where(TransformJob.id == j1)
            .values(status="running", started_at=datetime.now(UTC) - timedelta(hours=3))
        )
        await db.commit()
    assert await run_transform(ctx(app.state.transforms), j2) == "done"


def test_f6sec_f39_el_worker_no_guarda_resultados_de_arq() -> None:
    from rastro_worker.main import WorkerSettings

    assert WorkerSettings.keep_result == 0
    names = {getattr(f, "name", getattr(f, "__name__", "")) for f in WorkerSettings.functions}
    assert "run_transform" in names


async def test_f6sec_quitar_de_la_cola_si_redis_falla_no_rompe_la_peticion() -> None:
    """La BD ya está confirmada cuando se limpia Redis: si Redis falla se registra y se sigue; el
    worker descarta luego los jobs sin fila en la BD."""
    import uuid as _uuid

    from redis.exceptions import ConnectionError as RedisConnectionError

    from rastro_api.core.transforms import queue as q

    class Broken:
        default_queue_name = "arq:queue"

        def pipeline(self, **kw: object) -> object:
            raise RedisConnectionError("redis caído")

    await q.remove(Broken(), [_uuid.uuid4()])  # type: ignore[arg-type]
