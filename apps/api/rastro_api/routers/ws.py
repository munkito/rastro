"""WebSocket de una ejecución (F2-04): retransmite el canal de Redis que publica el worker.

Autenticación con la cookie de sesión y comprobación de `Origin` (un navegador siempre lo envía:
así otra web no puede abrir el canal con la cookie del usuario). Primero manda el estado de la
ejecución; después cada evento (`job`, `log`, `progress`, `ops`, `done`, `cancelled`) hasta el fin.
"""

import asyncio
import json
from collections.abc import Awaitable, Callable
from typing import Any
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.auth import sessions
from rastro_api.core.cases.access import load_graph, parse_id
from rastro_api.core.transforms.queue import channel
from rastro_api.db.base import get_engine
from rastro_api.db.models import User
from rastro_api.db.transform_models import TransformJob, TransformRun
from rastro_api.routers.runs import run_out
from rastro_api.settings import get_settings

router = APIRouter(tags=["transforms"])
FINAL = {"done", "cancelled"}
IDLE_PING = 25.0


def origin_ok(origin: str | None, public_url: str) -> bool:
    if origin is None:  # el contrato exige Origin igual a RASTRO_PUBLIC_URL; sin él, se rechaza
        return False
    a, b = urlsplit(origin), urlsplit(public_url)
    return (a.scheme, a.netloc.lower()) == (b.scheme, b.netloc.lower())


async def authorize(
    db: AsyncSession, redis: Redis, token: str | None, run_id: str
) -> tuple[TransformRun, list[TransformJob]]:
    """La ejecución si el usuario de la sesión puede ver su caso; `HTTPException` si no."""
    s = get_settings()
    uid = await sessions.lookup(redis, token, s.session_ttl_seconds, s.session_max_age_seconds)
    user = await db.get(User, uid) if uid else None
    if user is None or user.disabled:
        raise HTTPException(401, "not_authenticated")
    run = await db.get(TransformRun, parse_id(run_id))
    if run is None:
        raise HTTPException(404, "not_found")
    await load_graph(db, user, str(run.graph_id))
    jobs = (await db.scalars(select(TransformJob).where(TransformJob.run_id == run.id))).all()
    return run, list(jobs)


async def relay(
    redis: Redis, run_id: str, send: Callable[[str], Awaitable[None]], *, already_final: bool
) -> None:
    """Reenvía los eventos hasta `done` o `cancelled`. Se suscribe antes de leer el estado."""
    if already_final:
        return
    sub = redis.pubsub()
    await sub.subscribe(channel(run_id))
    try:
        loop = asyncio.get_running_loop()
        last = loop.time()
        while True:
            msg = await sub.get_message(ignore_subscribe_messages=True, timeout=IDLE_PING)
            if msg is None:  # también la confirmación de la suscripción, que vuelve en seguida
                if loop.time() - last >= IDLE_PING:
                    await send('{"type":"ping"}')
                    last = loop.time()
                continue
            last = loop.time()
            data = msg["data"].decode() if isinstance(msg["data"], bytes) else str(msg["data"])
            await send(data)
            if json.loads(data).get("type") in FINAL:
                return
    finally:
        await sub.aclose()  # type: ignore[no-untyped-call]


@router.websocket("/api/ws/runs/{run_id}")
async def run_events(ws: WebSocket, run_id: str) -> None:
    # se acepta el handshake y se cierra con el código del contrato (4401/4403/4404): si se cerrara
    # antes, el navegador solo vería un HTTP 403 sin código de cierre
    if not origin_ok(ws.headers.get("origin"), get_settings().public_url):
        await ws.accept()
        await ws.close(code=4403)
        return
    redis: Redis = ws.app.state.redis
    try:
        async with AsyncSession(get_engine()) as db:
            run, jobs = await authorize(db, redis, ws.cookies.get(sessions.COOKIE_NAME), run_id)
            snapshot: dict[str, Any] = {"type": "snapshot", "run": run_out(run, jobs)}
    except HTTPException as exc:
        await ws.accept()
        await ws.close(code=4000 + exc.status_code)
        return
    await ws.accept()
    sub_task = asyncio.create_task(
        relay(redis, run_id, ws.send_text, already_final=run.status in FINAL)
    )
    await ws.send_text(json.dumps(snapshot, default=str))
    recv = asyncio.create_task(ws.receive_text())
    try:
        await asyncio.wait({sub_task, recv}, return_when=asyncio.FIRST_COMPLETED)
    except WebSocketDisconnect:
        pass
    finally:
        for t in (sub_task, recv):
            t.cancel()
        await asyncio.gather(sub_task, recv, return_exceptions=True)
    if sub_task.done() and not sub_task.cancelled() and sub_task.exception() is None:
        await ws.close()
