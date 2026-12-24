"""Límite general de peticiones a la API (F8-05): por sesión y por IP, en Redis.

Ventana fija de un minuto (`INCR` y `EXPIRE`): sencilla, atómica entre procesos y barata.
La sesión se identifica por un resumen de su cookie (sin consultar la BD): quien cambie de
cookie para saltarse el límite sigue topado por su IP. `GET /api/health` y lo que no es
`/api/` no cuentan. Si Redis falla, la petición pasa: el límite protege, pero no tumba la API.
"""

import hashlib
import logging
import time
from collections.abc import Awaitable, Callable

from fastapi import Request, Response
from fastapi.responses import JSONResponse

from rastro_api.core.auth.deps import client_ip
from rastro_api.core.auth.sessions import COOKIE_NAME
from rastro_api.settings import get_settings

log = logging.getLogger("rastro.ratelimit")
WINDOW = 60
EXEMPT = frozenset({"/api/health"})

Next = Callable[[Request], Awaitable[Response]]


def _keys(request: Request, window: int) -> list[tuple[str, int]]:
    s = get_settings()
    keys: list[tuple[str, int]] = []
    if s.api_rate_per_ip_min:
        keys.append((f"rl:ip:{client_ip(request)}:{window}", s.api_rate_per_ip_min))
    cookie = request.cookies.get(COOKIE_NAME)
    if cookie and s.api_rate_per_min:
        digest = hashlib.sha256(cookie.encode()).hexdigest()[:32]
        keys.append((f"rl:s:{digest}:{window}", s.api_rate_per_min))
    return keys


async def rate_limit(request: Request, call_next: Next) -> Response:
    path = request.url.path
    if not path.startswith("/api/") or path in EXEMPT:
        return await call_next(request)
    now = time.time()
    window = int(now // WINDOW)
    keys = _keys(request, window)
    if keys:
        try:
            pipe = request.app.state.redis.pipeline()
            for key, _ in keys:
                pipe.incr(key)
                pipe.expire(key, WINDOW * 2)
            counts = (await pipe.execute())[::2]
        except Exception:  # Redis caído: no se corta la API (queda registrado)
            log.warning("rate_limit_unavailable")
            return await call_next(request)
        if any(int(n) > limit for n, (_, limit) in zip(counts, keys, strict=True)):
            retry = max(1, int((window + 1) * WINDOW - now) + 1)
            return JSONResponse(
                {"detail": "too_many_requests"},
                429,
                headers={"Retry-After": str(min(retry, WINDOW))},
            )
    return await call_next(request)
