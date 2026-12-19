"""Ejecuta una exportación síncrona con un solo hueco para todo el proceso (F-3).

Cada exportación reúne el grafo (varias copias en memoria) y lo serializa en un hilo. `wait_for`
no para un hilo, así que el hueco se libera cuando el hilo termina de verdad, no al agotarse la
espera: si no, varios hilos zombis acumularían memoria hasta tumbar la API (512 MiB).
"""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

from rastro_sdk.formats import ExporterSpec, ExportGraph

EXPORT_TIMEOUT = 120.0
EXPORT_CONCURRENCY = 1
_SLOTS = asyncio.Semaphore(EXPORT_CONCURRENCY)


class ExportRejected(Exception):
    def __init__(self, status: int, code: str) -> None:
        super().__init__(code)
        self.status, self.code = status, code


async def run_export(
    gather: Callable[[], Awaitable[ExportGraph]], spec: ExporterSpec
) -> tuple[ExportGraph, bytes]:
    """Reúne y escribe. 429 `export_busy` si ya hay otra en curso; 503 si pasa de EXPORT_TIMEOUT."""
    if _SLOTS.locked():
        raise ExportRejected(429, "export_busy")
    slots = _SLOTS
    await slots.acquire()
    work: asyncio.Future[bytes] | None = None
    try:
        try:
            eg = await asyncio.wait_for(gather(), EXPORT_TIMEOUT)
        except TimeoutError:
            raise ExportRejected(503, "export_timeout") from None
        work = asyncio.ensure_future(asyncio.to_thread(spec.write, eg))

        def _done(f: "asyncio.Future[Any]") -> None:
            if not f.cancelled():
                f.exception()  # se da por leída: ya se contestó al cliente
            slots.release()

        work.add_done_callback(_done)
        try:
            body = await asyncio.wait_for(asyncio.shield(work), EXPORT_TIMEOUT)
        except TimeoutError:
            raise ExportRejected(503, "export_timeout") from None
        return eg, body
    finally:
        if work is None:  # el hilo nunca arrancó: el hueco se devuelve aquí
            slots.release()
