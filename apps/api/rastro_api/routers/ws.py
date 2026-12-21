"""WebSocket de una ejecución (F2-04): retransmite el canal de Redis que publica el worker.

Autenticación con la cookie de sesión y comprobación de `Origin` (un navegador siempre lo envía:
así otra web no puede abrir el canal con la cookie del usuario). Primero manda el estado de la
ejecución; después cada evento (`job`, `log`, `progress`, `ops`, `done`, `cancelled`) hasta el fin.

Auditoría de seguridad:
- F15: mientras está abierto, cada `RECHECK_SECONDS` (y antes de enviar si toca) vuelve a
  comprobar la sesión, que el usuario siga activo y que siga viendo el caso; si no, cierra con
  4401 o 4404, igual que en el handshake.
- F12: como mucho `MAX_RUN_SOCKETS_PER_USER` por usuario (4429) y `MAX_RUN_SOCKETS_PER_PROCESS`
  por proceso (4503), porque cada uno ocupa una conexión pub/sub de Redis.
"""

import asyncio
import json
import uuid
from collections.abc import Awaitable, Callable, Collection
from typing import Any
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.auth import sessions
from rastro_api.core.cases.access import load_graph, parse_id
from rastro_api.core.transforms import socket_limits
from rastro_api.core.transforms.queue import channel
from rastro_api.db.base import get_engine
from rastro_api.db.models import User
from rastro_api.db.transform_models import TransformJob, TransformRun
from rastro_api.routers.runs import run_out
from rastro_api.settings import get_settings

router = APIRouter(tags=["transforms"])
FINAL = {"done", "cancelled"}
IDLE_PING = 25.0
RECHECK_SECONDS = 10.0

Check = Callable[[], Awaitable[None]]


def origin_ok(origin: str | None, public_url: str) -> bool:
    if origin is None:  # el contrato exige Origin igual a RASTRO_PUBLIC_URL; sin él, se rechaza
        return False
    a, b = urlsplit(origin), urlsplit(public_url)
    return (a.scheme, a.netloc.lower()) == (b.scheme, b.netloc.lower())


async def _user(db: AsyncSession, redis: Redis, token: str | None, *, slide: bool) -> User:
    s = get_settings()
    uid = await sessions.lookup(
        redis, token, s.session_ttl_seconds, s.session_max_age_seconds, slide=slide
    )
    user = await db.get(User, uid) if uid else None
    if user is None or user.disabled:
        raise HTTPException(401, "not_authenticated")
    return user


async def _authorize(
    db: AsyncSession, redis: Redis, token: str | None, run_id: str
) -> tuple[User, TransformRun, list[TransformJob]]:
    user = await _user(db, redis, token, slide=True)
    run = await db.get(TransformRun, parse_id(run_id))
    if run is None:
        raise HTTPException(404, "not_found")
    await load_graph(db, user, str(run.graph_id))
    jobs = (await db.scalars(select(TransformJob).where(TransformJob.run_id == run.id))).all()
    return user, run, list(jobs)


async def authorize(
    db: AsyncSession, redis: Redis, token: str | None, run_id: str
) -> tuple[TransformRun, list[TransformJob]]:
    """La ejecución si el usuario de la sesión puede ver su caso; `HTTPException` si no."""
    _, run, jobs = await _authorize(db, redis, token, run_id)
    return run, jobs


def access_check(redis: Redis, token: str | None, graph_id: str) -> Check:
    """Comprobación repetible (F15): sesión viva, usuario activo y acceso al caso del grafo.
    Lanza `HTTPException` (401 o 404) si ya no se cumple."""

    async def check() -> None:
        async with AsyncSession(get_engine()) as db:
            user = await _user(db, redis, token, slide=False)
            await load_graph(db, user, graph_id)

    return check


async def relay(
    redis: Redis,
    run_id: str,
    send: Callable[[str], Awaitable[None]],
    *,
    already_final: bool,
    check: Check | None = None,
    check_every: float = RECHECK_SECONDS,
    channel_name: str | None = None,
    final: Collection[str] = FINAL,
) -> None:
    """Reenvía los eventos hasta uno de `final` (`done` o `cancelled`). Con `check`, la llama
    cada `check_every` segundos (también sin eventos) y siempre antes de enviar si ya toca; si
    lanza, se para. `channel_name` y `final` los cambia el WebSocket de machines (F5)."""
    if already_final:
        return
    sub = redis.pubsub()
    await sub.subscribe(channel_name or channel(run_id))
    try:
        loop = asyncio.get_running_loop()
        last = checked = loop.time()
        wait = min(IDLE_PING, max(check_every, 0.05)) if check else IDLE_PING

        async def recheck() -> None:
            nonlocal checked
            if check is not None and loop.time() - checked >= check_every:
                await check()
                checked = loop.time()

        while True:
            msg = await sub.get_message(ignore_subscribe_messages=True, timeout=wait)
            await recheck()
            if msg is None:  # también la confirmación de la suscripción, que vuelve en seguida
                if loop.time() - last >= IDLE_PING:
                    await send('{"type":"ping"}')
                    last = loop.time()
                continue
            last = loop.time()
            data = msg["data"].decode() if isinstance(msg["data"], bytes) else str(msg["data"])
            await send(data)
            if json.loads(data).get("type") in final:
                return
    finally:
        await sub.aclose()  # type: ignore[no-untyped-call]


async def _close(ws: WebSocket, code: int) -> None:
    await ws.accept()
    await ws.close(code=code)


@router.websocket("/api/ws/runs/{run_id}")
async def run_events(ws: WebSocket, run_id: str) -> None:
    # se acepta el handshake y se cierra con el código del contrato (4401/4403/4404/4429/4503):
    # si se cerrara antes, el navegador solo vería un HTTP 403 sin código de cierre
    if not origin_ok(ws.headers.get("origin"), get_settings().public_url):
        await _close(ws, 4403)
        return
    redis: Redis = ws.app.state.redis
    token = ws.cookies.get(sessions.COOKIE_NAME)
    try:
        async with AsyncSession(get_engine()) as db:
            user, run, jobs = await _authorize(db, redis, token, run_id)
            snapshot: dict[str, Any] = {"type": "snapshot", "run": run_out(run, jobs)}
    except HTTPException as exc:
        await _close(ws, 4000 + exc.status_code)
        return
    final = run.status in FINAL
    if final:  # nada que retransmitir: no ocupa sitio
        await ws.accept()
        await ws.send_text(json.dumps(snapshot, default=str))
        await ws.close()
        return
    if not socket_limits.take_slot():
        await _close(ws, 4503)
        return
    uid, conn = str(user.id), uuid.uuid4().hex
    try:
        if not await socket_limits.acquire(redis, uid, conn):
            await _close(ws, 4429)
            return
        try:
            await _serve(
                ws,
                redis,
                run_id,
                snapshot,
                access_check(redis, token, str(run.graph_id)),
                uid,
                conn,
            )
        finally:
            await socket_limits.release(redis, uid, conn)
    finally:
        socket_limits.free_slot()


async def _serve(
    ws: WebSocket,
    redis: Redis,
    run_id: str,
    snapshot: dict[str, Any],
    allowed: Check,
    uid: str,
    conn: str,
) -> None:
    async def check() -> None:
        await allowed()
        await socket_limits.renew(redis, uid, conn)

    await ws.accept()
    sub_task = asyncio.create_task(
        relay(redis, run_id, ws.send_text, already_final=False, check=check)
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
    if not sub_task.done() or sub_task.cancelled():
        return
    exc = sub_task.exception()
    if exc is None:
        await ws.close()
    elif isinstance(exc, HTTPException):  # acceso revocado (F15)
        await ws.close(code=4000 + exc.status_code)
