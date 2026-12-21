"""Ejecuciones de machines en las pruebas (F5 · E4): transforms `demo`, machines propias y un
worker en proceso que vacía la cola de arq (`drain`), con su deduplicación de ids incluida."""

import uuid
from collections.abc import Awaitable, Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from arq.connections import ArqRedis
from arq.constants import job_key_prefix
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.transforms.registry import TransformRegistry
from rastro_api.db.base import get_engine
from rastro_api.db.machine_models import MachineRun
from rastro_api.db.models import Graph
from rastro_api.main import app
from rastro_api.routers.common import master_key
from rastro_worker.execute import run_transform
from rastro_worker.machine_tick import machine_tick
from rastro_worker.machines import advance_machine
from tests.conftest import Client
from tests.graph_api_helpers import add, new_graph, post_ok
from tests.transform_fixtures import demo_registry

# run → filter → bookmark → prompt_user → select → run
FLOW = """\
display_name: Flujo de prueba
input: rastro.DNSName
steps:
  - run: demo.x.dns_to_ip
    settings: {n: 3}
  - filter: {where: "value != '192.0.2.2'"}
  - bookmark: red
  - prompt_user: {text: "¿Seguir?", timeout: 600}
  - select: {type: rastro.DNSName}
  - run: demo.x.dns_to_ip
"""

ONE_RUN = """\
display_name: Un paso
input: rastro.DNSName
steps:
  - run: demo.x.dns_to_ip
"""


@pytest.fixture
def reg(tmp_path: Path) -> Iterator[TransformRegistry]:
    old = app.state.transforms
    app.state.transforms = r = demo_registry(tmp_path)
    yield r
    app.state.transforms = old


def wctx(reg: TransformRegistry) -> dict[str, Any]:
    """El `ctx` de arq del worker, con el pool de la API como `redis` (encola y publica)."""
    return {
        "redis": app.state.arq,
        "registry": reg,
        "catalog": app.state.catalog,
        "master": master_key(),
        "allow": (),
    }


JOBS: dict[str, Callable[..., Awaitable[Any]]] = {
    "run_transform": run_transform,
    "advance_machine": advance_machine,
}


async def take_jobs(only: str | None = None) -> list[tuple[str, list[Any]]]:
    """Saca de la cola de arq los jobs en cola (los de `only`, si se da)."""
    pool: ArqRedis = app.state.arq
    out = []
    for jd in await pool.queued_jobs():
        if only is not None and jd.function != only:
            continue
        assert jd.job_id is not None
        await pool.zrem(pool.default_queue_name, jd.job_id)
        await pool.delete(job_key_prefix + jd.job_id)
        out.append((jd.function, list(jd.args)))
    return out


async def drain(ctx: dict[str, Any], *, rounds: int = 30, only: str | None = None) -> int:
    """Ejecuta lo encolado hasta que no queda nada. Devuelve cuántos jobs corrió."""
    n = 0
    for _ in range(rounds):
        jobs = await take_jobs(only)
        if not jobs:
            return n
        for fn, args in jobs:
            await JOBS[fn](ctx, *args)
            n += 1
    return n


async def tick(ctx: dict[str, Any]) -> int:
    return await machine_tick(ctx)


async def create_machine(client: Client, yaml: str) -> str:
    r = await client.post("/api/machines", json={"yaml": yaml})
    assert r.status_code == 201, r.text
    ref: str = r.json()["ref"]
    return ref


async def graph_dns(client: Client, *values: str) -> tuple[str, list[str]]:
    _, gid = await new_graph(client)
    res = await post_ok(client, gid, 0, add(*values, type_id="rastro.DNSName"))
    ids = [f["id"] for f in res["results"][0]["effects"] if f["kind"] == "id_map"]
    return gid, ids


async def launch(client: Client, gid: str, ref: str, ids: list[str], **kw: Any) -> Any:
    return await client.post(
        f"/api/graphs/{gid}/machine-runs", json={"machine_ref": ref, "entity_ids": ids, **kw}
    )


async def launched(
    client: Client, yaml: str, *values: str, **kw: Any
) -> tuple[str, dict[str, Any]]:
    ref = await create_machine(client, yaml)
    gid, ids = await graph_dns(client, *(values or ("www.ejemplo.com",)))
    r = await launch(client, gid, ref, ids, **kw)
    assert r.status_code == 202, r.text
    return gid, r.json()


async def get_run(client: Client, run_id: str) -> dict[str, Any]:
    r = await client.get(f"/api/machine-runs/{run_id}")
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    return body


async def db_run(run_id: str) -> MachineRun:
    async with AsyncSession(get_engine()) as db:
        run = await db.scalar(select(MachineRun).where(MachineRun.id == uuid.UUID(run_id)))
        assert run is not None
        return run


async def case_of(gid: str) -> str:
    async with AsyncSession(get_engine()) as db:
        graph = await db.get(Graph, uuid.UUID(gid))
        assert graph is not None
        return str(graph.case_id)


async def add_member(admin: Client, gid: str, username: str, role: str) -> None:
    users = {u["username"]: u["id"] for u in (await admin.get("/api/users")).json()}
    cid = await case_of(gid)
    r = await admin.put(f"/api/cases/{cid}/members/{users[username]}", json={"role": role})
    assert r.status_code == 200, r.text
