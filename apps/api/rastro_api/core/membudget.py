"""Presupuesto de memoria de todo el proceso de la API (F12, escaneo del 24/12/2026).

La API corre con 512 MiB (`mem_limit` de docker-compose). Antes, exportar, `/state`, las vistas
previas y las subidas tenían cada una sus huecos medidos contra los 512 MiB enteros y juntas los
pasaban. Ahora lo que guarda cuerpos grandes en memoria (`/state` y exportar) reserva aquí su peor
caso en bytes y, si no cabe, responde 429 (`*_busy`). El reparto, que suma `API_LIMIT`:

| Parte                                          | MiB |
|------------------------------------------------|-----|
| Base (intérprete, catálogo, conexiones, hilos) | 128 |
| `POOL`: `/state` y exportar                    | 256 |
| Subidas (2 x 50 MiB) y vistas previas (2 hilos) | 128 |

Lo de la última fila ya tiene tope propio (`RASTRO_IMPORT_MAX_BYTES`, `PREVIEW_CONCURRENCY`) y no
reserva aquí. `tests/test_membudget.py` comprueba que las cifras siguen sumando.
"""

import asyncio

MIB = 1024 * 1024
API_LIMIT = 512 * MIB
BASELINE = 128 * MIB
POOL_BYTES = 256 * MIB
UPLOAD_AND_PREVIEW = 128 * MIB
POLL = 0.05


class MemoryBudget:
    """Bytes reservables. Con asyncio, comprobar y tomar sin `await` en medio es atómico."""

    def __init__(self, total: int) -> None:
        self.total = total
        self.used = 0

    def try_reserve(self, n: int) -> bool:
        if n < 0 or self.used + n > self.total:
            return False
        self.used += n
        return True

    async def reserve(self, n: int, wait: float = 0.0) -> bool:
        """Reserva `n` bytes, esperando hasta `wait` segundos a que se liberen."""
        loop = asyncio.get_running_loop()
        end = loop.time() + wait
        while not self.try_reserve(n):
            if loop.time() >= end:
                return False
            await asyncio.sleep(POLL)
        return True

    def release(self, n: int) -> None:
        self.used = max(0, self.used - n)


POOL = MemoryBudget(POOL_BYTES)
