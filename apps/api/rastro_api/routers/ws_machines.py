"""WebSocket de una ejecución de machine (F5-15; docs/api/F5.md §3).

Mismas reglas que `/api/ws/runs/{id}` (ws.py): `Origin` igual a `RASTRO_PUBLIC_URL` (4403),
cookie de sesión (4401), acceso al caso (4404), recomprobación cada 10 s, `ping` cada 25 s y los
mismos topes por usuario (4429) y por proceso (4503), compartidos con el de ejecuciones. Primero
manda `snapshot` y después retransmite `machine_run:<id>:events` hasta `done`, `error` o
`cancelled`.
"""

import asyncio
import json
import uuid
from typing import Any

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.auth import sessions
from rastro_api.core.cases.access import load_graph, parse_id
from rastro_api.core.machines import views
from rastro_api.core.machines.events import FINAL_EVENTS, channel
from rastro_api.core.machines.state import TERMINAL
from rastro_api.core.transforms import socket_limits
from rastro_api.db.base import get_engine
from rastro_api.db.machine_models import MachineRun
from rastro_api.routers import ws as ws_runs
from rastro_api.routers.ws import Check, _close, _user, access_check, origin_ok, relay
from rastro_api.settings import get_settings

router = APIRouter(tags=["machines"])


async def _authorize(
    db: AsyncSession, redis: Redis, token: str | None, run_id: str
) -> tuple[str, MachineRun, dict[str, Any]]:
    user = await _user(db, redis, token, slide=True)
    run = await db.get(MachineRun, parse_id(run_id))
    if run is None:
        raise HTTPException(404, "not_found")
    await load_graph(db, user, str(run.graph_id))
    return str(user.id), run, await views.full(db, run)


@router.websocket("/api/ws/machine-runs/{run_id}")
async def machine_run_events(ws: WebSocket, run_id: str) -> None:
    if not origin_ok(ws.headers.get("origin"), get_settings().public_url):
        await _close(ws, 4403)
        return
    redis: Redis = ws.app.state.redis
    token = ws.cookies.get(sessions.COOKIE_NAME)
    try:
        async with AsyncSession(get_engine()) as db:
            uid, run, out = await _authorize(db, redis, token, run_id)
    except HTTPException as exc:
        await _close(ws, 4000 + exc.status_code)
        return
    snapshot = json.dumps({"type": "snapshot", "run": out}, default=str)
    if run.status in TERMINAL:  # nada que retransmitir: no ocupa sitio
        await ws.accept()
        await ws.send_text(snapshot)
        await ws.close()
        return
    if not socket_limits.take_slot():
        await _close(ws, 4503)
        return
    conn = uuid.uuid4().hex
    try:
        if not await socket_limits.acquire(redis, uid, conn):
            await _close(ws, 4429)
            return
        try:
            allowed = access_check(redis, token, str(run.graph_id))
            await _serve(ws, redis, str(run.id), snapshot, allowed, uid, conn)
        finally:
            await socket_limits.release(redis, uid, conn)
    finally:
        socket_limits.free_slot()


async def _serve(
    ws: WebSocket, redis: Redis, run_id: str, snapshot: str, allowed: Check, uid: str, conn: str
) -> None:
    async def check() -> None:
        await allowed()
        await socket_limits.renew(redis, uid, conn)

    await ws.accept()
    sub_task = asyncio.create_task(
        relay(
            redis,
            run_id,
            ws.send_text,
            already_final=False,
            check=check,
            check_every=ws_runs.RECHECK_SECONDS,
            channel_name=channel(run_id),
            final=FINAL_EVENTS,
        )
    )
    await ws.send_text(snapshot)
    recv = asyncio.create_task(ws.receive_text())
    try:
        await asyncio.wait({sub_task, recv}, return_when=asyncio.FIRST_COMPLETED)
    except WebSocketDisconnect:
        pass
    finally:
        for t in (sub_task, recv):
            t.cancel()
        await asyncio.gather(sub_task, recv, return_exceptions=True)
    if not sub_task.done() or sub_task.cancelled():
        return
    exc = sub_task.exception()
    if exc is None:
        await ws.close()
    elif isinstance(exc, HTTPException):  # acceso revocado (F15)
        await ws.close(code=4000 + exc.status_code)
