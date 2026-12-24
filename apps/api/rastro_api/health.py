"""`GET /api/health`: base de datos y Redis, sin sesión y fuera del límite de peticiones (F8-05).

Como no cuenta en el límite, un aluvión no puede tomar una conexión del pool por petición (pista 5
del escaneo de F8, 24/12/2026): las comprobaciones se hacen de una en una y su resultado vale
`TTL_S` segundos para todas las que lleguen mientras tanto.
"""

import asyncio
import time
from typing import Any

from sqlalchemy import text

from rastro_api.db.base import get_engine

TTL_S = 1.0


async def probe(redis: Any) -> dict[str, str]:
    status = {"status": "ok", "db": "ok", "redis": "ok"}
    try:
        async with get_engine().connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception:
        status["db"] = status["status"] = "error"
    try:
        await redis.ping()
    except Exception:
        status["redis"] = status["status"] = "error"
    return status


class HealthCheck:
    """Una comprobación a la vez y su resultado reutilizado `TTL_S` segundos."""

    def __init__(self) -> None:
        self._lock: asyncio.Lock | None = None  # se crea en el bucle que sirve la API
        self._at = 0.0
        self._last: dict[str, str] | None = None

    async def __call__(self, redis: Any) -> dict[str, str]:
        if self._lock is None:
            self._lock = asyncio.Lock()
        async with self._lock:
            if self._last is None or time.monotonic() - self._at >= TTL_S:
                self._last = await probe(redis)
                self._at = time.monotonic()
            return dict(self._last)
