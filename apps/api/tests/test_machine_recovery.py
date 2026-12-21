"""Reinicios, avances duplicados y barrido (F5-14): los jobs huérfanos pasan a error y la machine
sigue sin repetir pasos; dos avances a la vez dan uno; el barrido recoge lo perdido, cierra las
preguntas caducadas y las que pasan del plazo, y no corre dos veces a la vez."""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.machines.control import advance_run
from rastro_api.core.machines.deps import Deps
from rastro_api.core.transforms.registry import TransformRegistry
from rastro_api.db.base import get_engine
from rastro_api.db.machine_models import MachineRun
from rastro_api.db.transform_models import TransformJob, TransformRun
from rastro_api.main import app
from rastro_api.routers.common import master_key
from rastro_worker.machine_tick import LOCK
from rastro_worker.recovery import fail_running_transform_jobs
from tests.conftest import Client
from tests.machine_run_fixtures import (
    FLOW,
    drain,
    get_run,
    launched,
    take_jobs,
    tick,
    wctx,
)

pytest_plugins = ["tests.machine_run_fixtures"]


TWO_RUNS = """\
display_name: Dos pasos
input: rastro.DNSName
steps:
  - run: demo.x.dns_to_ip
  - select: {type: rastro.DNSName}
  - run: demo.x.dns_to_ip
"""

WAIT = """\
display_name: Espera
input: rastro.DNSName
steps:
  - wait: 30
  - bookmark: red
"""


async def _set(run_id: str, **values: Any) -> None:
    async with AsyncSession(get_engine()) as db:
        await db.execute(
            update(MachineRun).where(MachineRun.id == uuid.UUID(run_id)).values(**values)
        )
        await db.commit()


async def test_reinicio_a_mitad_de_un_paso(admin: Client, reg: TransformRegistry) -> None:
    ctx = wctx(reg)
    _, run = await launched(admin, TWO_RUNS)
    await drain(ctx, only="advance_machine")
    # el worker tomó el job (en curso) y murió: arq ya no lo tiene
    assert len(await take_jobs("run_transform")) == 1
    async with AsyncSession(get_engine()) as db:
        await db.execute(
            update(TransformJob).values(status="running", started_at=datetime.now(UTC))
        )
        await db.commit()
    assert await fail_running_transform_jobs(app.state.arq) == 1
    await drain(ctx)
    got = await get_run(admin, run["id"])
    assert got["status"] == "done", got
    assert [s["seq"] for s in got["steps"]] == [1, 2, 3]  # ningún paso repetido
    assert "1 jobs con error" in (got["steps"][0]["note"] or "")


async def test_dos_avances_a_la_vez_dan_uno(admin: Client, reg: TransformRegistry) -> None:
    _, run = await launched(admin, TWO_RUNS)
    await take_jobs()
    rid = uuid.UUID(run["id"])

    async def one() -> str | None:
        async with AsyncSession(get_engine(), expire_on_commit=False) as db:
            deps = Deps(app.state.redis, reg, app.state.catalog, master_key())
            status = await advance_run(db, rid, 0, deps)
            await db.commit()
            return status

    results = await asyncio.gather(one(), one())
    assert sorted(results, key=str) == ["running", "running"]
    async with AsyncSession(get_engine()) as db:
        n = await db.scalar(
            select(func.count()).select_from(TransformRun).where(TransformRun.machine_run_id == rid)
        )
    assert n == 1
    assert (await get_run(admin, run["id"]))["step_seq"] == 1


async def test_el_barrido_recoge_un_avance_perdido(admin: Client, reg: TransformRegistry) -> None:
    ctx = wctx(reg)
    _, run = await launched(admin, TWO_RUNS)
    assert await take_jobs() != []  # el encolado se perdió
    assert await tick(ctx) == 1
    jobs = await app.state.arq.queued_jobs()
    assert [j.job_id for j in jobs] == [f"mr:{run['id']}:0t"]
    await drain(ctx)
    assert (await get_run(admin, run["id"]))["status"] == "done"


async def test_el_barrido_no_corre_dos_veces(admin: Client, reg: TransformRegistry) -> None:
    async with get_engine().connect() as conn:
        await conn.execute(text("SELECT pg_advisory_lock(hashtextextended(:k, 0))"), {"k": LOCK})
        try:
            assert await tick(wctx(reg)) == -1
        finally:
            await conn.execute(
                text("SELECT pg_advisory_unlock(hashtextextended(:k, 0))"), {"k": LOCK}
            )
    assert await tick(wctx(reg)) == 0


async def test_pregunta_caducada(admin: Client, reg: TransformRegistry) -> None:
    ctx = wctx(reg)
    _, run = await launched(admin, FLOW)
    await drain(ctx)
    got = await get_run(admin, run["id"])
    prompt = got["prompt"]
    past = (datetime.now(UTC) - timedelta(seconds=1)).isoformat()
    async with AsyncSession(get_engine()) as db:
        row = await db.get(MachineRun, uuid.UUID(run["id"]))
        assert row is not None and row.prompt is not None
        row.prompt = {**row.prompt, "expires_at": past}
        await db.commit()
    r = await admin.post(
        f"/api/machine-runs/{run['id']}/answer",
        json={"prompt_id": prompt["prompt_id"], "answer": "continue"},
    )
    assert r.status_code == 409 and r.json()["detail"] == "prompt_expired"
    await tick(ctx)
    got = await get_run(admin, run["id"])
    assert got["status"] == "cancelled" and got["error"]["code"] == "prompt_timeout"


async def test_plazo_de_24_horas(admin: Client, reg: TransformRegistry) -> None:
    ctx = wctx(reg)
    _, run = await launched(admin, FLOW)
    await drain(ctx)
    await _set(run["id"], deadline_at=datetime.now(UTC) - timedelta(seconds=1))
    await tick(ctx)
    got = await get_run(admin, run["id"])
    assert got["status"] == "error" and got["error"]["code"] == "deadline"


async def test_wait_sigue_al_vencer(admin: Client, reg: TransformRegistry) -> None:
    ctx = wctx(reg)
    _, run = await launched(admin, WAIT)
    await drain(ctx)
    got = await get_run(admin, run["id"])
    assert got["status"] == "running" and got["resume_at"] is not None
    await tick(ctx)
    await drain(ctx)
    assert (await get_run(admin, run["id"]))["status"] == "running"  # aún no
    await _set(run["id"], resume_at=datetime.now(UTC) - timedelta(seconds=1))
    await tick(ctx)
    await drain(ctx)
    got = await get_run(admin, run["id"])
    assert got["status"] == "done" and [s["kind"] for s in got["steps"]] == ["wait", "bookmark"]
