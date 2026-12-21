"""WebSocket de una ejecución de machine (F5-15): `Origin` (4403), sesión (4401), acceso al caso
(4404), `snapshot` primero, retransmisión hasta el final y cierre al perder la sesión."""

import asyncio
import json
from typing import Any

import pytest

from rastro_api.core.auth import sessions
from rastro_api.core.machines.events import channel
from rastro_api.core.transforms.registry import TransformRegistry
from rastro_api.main import app
from rastro_api.routers import ws as ws_runs
from rastro_api.routers.ws_machines import machine_run_events
from rastro_api.settings import get_settings
from tests.conftest import Client, MakeClient
from tests.machine_run_fixtures import (
    FLOW,
    ONE_RUN,
    drain,
    launched,
    wctx,
)

pytest_plugins = ["tests.machine_run_fixtures"]


class FakeWS:
    """Lo que el endpoint usa de un `WebSocket` de Starlette."""

    def __init__(self, client: Client | None, origin: str | None = "default") -> None:
        if origin == "default":
            origin = get_settings().public_url
        self.headers = {"origin": origin} if origin else {}
        token = client.cookies.get(sessions.COOKIE_NAME) if client else None
        self.cookies = {sessions.COOKIE_NAME: token} if token else {}
        self.app = app
        self.sent: list[dict[str, Any]] = []
        self.closed: int | None = None
        self._never: asyncio.Future[str] = asyncio.get_running_loop().create_future()

    async def accept(self) -> None:
        pass

    async def close(self, code: int = 1000) -> None:
        self.closed = code

    async def send_text(self, text: str) -> None:
        self.sent.append(json.loads(text))

    async def receive_text(self) -> str:
        return await self._never


async def serve(ws: FakeWS, run_id: str) -> None:
    await asyncio.wait_for(machine_run_events(ws, run_id), 5)  # type: ignore[arg-type]


async def wait_for(ws: FakeWS, n: int) -> None:
    for _ in range(200):
        if len(ws.sent) >= n:
            return
        await asyncio.sleep(0.02)
    raise AssertionError(ws.sent)


async def test_origin_sesion_y_acceso(
    admin: Client, make_user: MakeClient, reg: TransformRegistry
) -> None:
    _, run = await launched(admin, ONE_RUN)
    for ws in (FakeWS(admin, origin=None), FakeWS(admin, origin="https://evil.example")):
        await serve(ws, run["id"])
        assert ws.closed == 4403 and ws.sent == []
    ws = FakeWS(None)
    await serve(ws, run["id"])
    assert ws.closed == 4401
    stranger = await make_user("sam")
    ws = FakeWS(stranger)
    await serve(ws, run["id"])
    assert ws.closed == 4404
    ws = FakeWS(admin)
    await serve(ws, "no-uuid")
    assert ws.closed == 4404


async def test_terminada_solo_manda_el_snapshot(admin: Client, reg: TransformRegistry) -> None:
    _, run = await launched(admin, ONE_RUN)
    assert (await admin.post(f"/api/machine-runs/{run['id']}/cancel")).status_code == 202
    ws = FakeWS(admin)
    await serve(ws, run["id"])
    assert [e["type"] for e in ws.sent] == ["snapshot"] and ws.closed == 1000
    assert ws.sent[0]["run"]["status"] == "cancelled"


async def test_retransmite_los_eventos_hasta_el_final(
    admin: Client, reg: TransformRegistry
) -> None:
    ctx = wctx(reg)
    _, run = await launched(admin, FLOW)
    ws = FakeWS(admin)
    task = asyncio.create_task(serve(ws, run["id"]))
    await wait_for(ws, 1)
    await asyncio.sleep(0.1)  # la suscripción
    await drain(ctx)  # hasta la pregunta
    await admin.post(f"/api/machine-runs/{run['id']}/cancel")
    await task
    types = [e["type"] for e in ws.sent]
    assert types[0] == "snapshot" and ws.sent[0]["run"]["status"] == "queued"
    for expected in ("status", "step_started", "step_finished", "ops_hint", "prompt"):
        assert expected in types, types
    assert types[-1] == "cancelled" and ws.closed == 1000
    finished = [e for e in ws.sent if e["type"] == "step_finished"]
    assert len(finished[0]["produced"]) == 3 and finished[0]["kind"] == "run"
    prompt = next(e for e in ws.sent if e["type"] == "prompt")
    assert prompt["prompt"]["text"] == "¿Seguir?"
    # el estado va antes del evento final
    assert types[-2] == "status" and ws.sent[-2]["status"] == "cancelled"


async def test_cierra_al_cerrar_la_sesion(
    admin: Client, reg: TransformRegistry, monkeypatch: pytest.MonkeyPatch
) -> None:

    monkeypatch.setattr(ws_runs, "RECHECK_SECONDS", 0.05)
    _, run = await launched(admin, ONE_RUN)
    ws = FakeWS(admin)
    task = asyncio.create_task(serve(ws, run["id"]))
    await wait_for(ws, 1)
    assert (await admin.post("/api/auth/logout")).status_code == 204
    await task
    assert ws.closed == 4401


async def test_canal_propio() -> None:
    assert channel("x") == "machine_run:x:events"
    await app.state.redis.publish(channel("x"), "{}")


async def test_step_finished_lleva_rango_y_jobs(admin: Client, reg: TransformRegistry) -> None:
    """E7: `op_seq_from/to`, `cached` y `failed` en el evento y en el GET."""
    ctx = wctx(reg)
    _, run = await launched(admin, ONE_RUN)
    ws = FakeWS(admin)
    task = asyncio.create_task(serve(ws, run["id"]))
    await wait_for(ws, 1)
    await asyncio.sleep(0.1)
    await drain(ctx)
    await task
    [ev] = [e for e in ws.sent if e["type"] == "step_finished"]
    assert {"op_seq_from", "op_seq_to", "cached", "failed"} <= ev.keys()
    assert (ev["cached"], ev["failed"]) == (0, 0)
    step = (await admin.get(f"/api/machine-runs/{run['id']}")).json()["steps"][0]
    assert (step["cached"], step["failed"]) == (0, 0) and "op_seq_from" in step
