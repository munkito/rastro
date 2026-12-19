"""Auditoría F18: los huecos de importación caducan si el worker muere y no se renuevan al
pedirlos sin éxito; una importación cancelada no se reencola."""

import time
import uuid
from typing import Any

from rastro_api.main import app
from rastro_worker import imports as wi
from tests.conftest import Client
from tests.graph_api_helpers import new_graph
from tests.test_imports_api import upload


def _id() -> str:
    return str(uuid.uuid4())


async def test_hueco_de_worker_muerto_caduca_solo() -> None:
    r = app.state.redis
    a, b, c = _id(), _id(), _id()
    assert await wi._slot(r, a) and await wi._slot(r, b)  # se «muere» el worker: no se liberan
    assert not await wi._slot(r, c)
    await r.zadd(wi.SLOT_KEY, {a: time.time() - 1, b: time.time() - 1})  # pasa el tiempo
    assert await wi._slot(r, c)


async def test_pedir_hueco_sin_conseguirlo_no_renueva_nada() -> None:
    r = app.state.redis
    a, b = _id(), _id()
    await wi._slot(r, a)
    await wi._slot(r, b)
    before = {m: await r.zscore(wi.SLOT_KEY, m) for m in (a, b)}
    for _ in range(5):
        assert not await wi._slot(r, _id())
    assert {m: await r.zscore(wi.SLOT_KEY, m) for m in (a, b)} == before
    assert await r.ttl(wi.SLOT_KEY) == -1  # sin EXPIRE que renovar


async def test_mismo_id_no_ocupa_dos_huecos() -> None:
    r = app.state.redis
    a = _id()
    assert await wi._slot(r, a) and await wi._slot(r, a)
    assert await r.zcard(wi.SLOT_KEY) == 1


class _Spy:
    def __init__(self) -> None:
        self.enqueued: list[Any] = []

    def __getattr__(self, name: str) -> Any:
        return getattr(app.state.redis, name)

    async def enqueue_job(self, *a: Any, **kw: Any) -> None:
        self.enqueued.append(a)


async def test_cancelada_no_se_reencola_y_en_cola_si(admin: Client) -> None:
    r = app.state.redis
    await wi._slot(r, _id())
    await wi._slot(r, _id())  # los dos huecos, ocupados
    _, gid = await new_graph(admin)
    exp = await admin.get(f"/api/graphs/{gid}/export", params={"format": "core.rastro"})
    _, gid2 = await new_graph(admin)
    job = (await upload(admin, gid2, exp.content, "x.rastro")).json()["import"]
    assert job["status"] == "queued"
    spy = _Spy()
    ctx = {"redis": spy}
    assert await wi.run_import(ctx, job["id"]) == "deferred" and len(spy.enqueued) == 1
    await admin.post(f"/api/imports/{job['id']}/cancel")
    assert await wi.run_import(ctx, job["id"]) == "skipped" and len(spy.enqueued) == 1
