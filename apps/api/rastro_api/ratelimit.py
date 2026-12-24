"""Límite general de peticiones a la API (F8-05): por sesión y por IP, en Redis.

Ventana fija de un minuto (`INCR` y `EXPIRE`): sencilla, atómica entre procesos y barata.
La sesión se identifica por un resumen de su cookie (sin consultar la BD): quien cambie de
cookie para saltarse el límite sigue topado por su IP. `GET /api/health` y lo que no es
`/api/` no cuentan.
Los WebSocket de `/api/ws/*` cuentan igual (`WebSocketRateLimit`).
Si Redis falla, la petición pasa: el límite protege, pero no tumba la API.
"""

import hashlib
import logging
import time
from collections.abc import Awaitable, Callable
from typing import cast

from fastapi import Request, Response
from fastapi.responses import JSONResponse
from starlette.requests import HTTPConnection
from starlette.types import ASGIApp, Receive, Scope, Send

from rastro_api.core.auth.deps import client_ip
from rastro_api.core.auth.ratelimit import ip_bucket
from rastro_api.core.auth.sessions import COOKIE_NAME
from rastro_api.settings import get_settings

log = logging.getLogger("rastro.ratelimit")
WINDOW = 60
EXEMPT = frozenset({"/api/health"})

Next = Callable[[Request], Awaitable[Response]]


def _keys(request: HTTPConnection, window: int) -> list[tuple[str, int]]:
    s = get_settings()
    keys: list[tuple[str, int]] = []
    if s.api_rate_per_ip_min:
        # IPv6 por su /64, como el límite de inicio de sesión (pista 35 del escaneo de F8)
        ip = ip_bucket(client_ip(cast(Request, request)))
        keys.append((f"rl:ip:{ip}:{window}", s.api_rate_per_ip_min))
    cookie = request.cookies.get(COOKIE_NAME)
    if cookie and s.api_rate_per_min:
        digest = hashlib.sha256(cookie.encode()).hexdigest()[:32]
        keys.append((f"rl:s:{digest}:{window}", s.api_rate_per_min))
    return keys


def _counted(path: str) -> bool:
    return path.startswith("/api/") and path not in EXEMPT


async def _retry_after(conn: HTTPConnection) -> int | None:
    """Cuenta la petición; los segundos de espera si pasa de algún tope, o None si entra."""
    now = time.time()
    window = int(now // WINDOW)
    keys = _keys(conn, window)
    if not keys:
        return None
    try:
        pipe = conn.app.state.redis.pipeline()
        for key, _ in keys:
            pipe.incr(key)
            pipe.expire(key, WINDOW * 2)
        counts = (await pipe.execute())[::2]
    except Exception:  # Redis caído: no se corta la API (queda registrado)
        log.warning("rate_limit_unavailable")
        return None
    if any(int(n) > limit for n, (_, limit) in zip(counts, keys, strict=True)):
        return min(max(1, int((window + 1) * WINDOW - now) + 1), WINDOW)
    return None


async def rate_limit(request: Request, call_next: Next) -> Response:
    if not _counted(request.url.path):
        return await call_next(request)
    retry = await _retry_after(request)
    if retry is not None:
        return JSONResponse(
            {"detail": "too_many_requests"}, 429, headers={"Retry-After": str(retry)}
        )
    return await call_next(request)


WS_LIMITED_CLOSE = 4429  # el mismo código que el tope de conexiones por usuario


class WebSocketRateLimit:
    """Cuenta los handshakes de `/api/ws/*` en los mismos contadores (F24, escaneo del 24/12/2026):
    el middleware HTTP de Starlette no ve los WebSocket. Al pasar del tope se acepta y se cierra
    con 4429, como el resto de rechazos del contrato (el navegador así ve el código)."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "websocket" or not _counted(scope["path"]):
            await self.app(scope, receive, send)
            return
        if await _retry_after(HTTPConnection(scope)) is None:
            await self.app(scope, receive, send)
            return
        await receive()  # websocket.connect
        await send({"type": "websocket.accept"})
        await send({"type": "websocket.close", "code": WS_LIMITED_CLOSE})
