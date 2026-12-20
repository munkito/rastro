"""Huecos de un proceso con tope global y tope por usuario (auditoría F6: F15, F35, F47).

Sirve para acotar la memoria de las peticiones que guardan un cuerpo grande entero (informes,
`/state`, exportar): cada una toma un hueco antes de reservar memoria y, si no hay, contesta 429
`*_busy`. Con tope por usuario, uno solo no puede acaparar los huecos de todos.
Decidido por Claude; revisable.
"""

import asyncio
from collections import Counter
from collections.abc import Hashable

POLL = 0.05


class UserSlots:
    """Un asyncio es de un solo hilo: contar y tomar sin `await` en medio es atómico."""

    def __init__(self, total: int, per_user: int) -> None:
        self.total, self.per_user = total, per_user
        self._used = 0
        self._by_user: Counter[Hashable] = Counter()

    def try_acquire(self, key: Hashable) -> bool:
        if self._used >= self.total or self._by_user[key] >= self.per_user:
            return False
        self._used += 1
        self._by_user[key] += 1
        return True

    async def acquire(self, key: Hashable, wait: float = 0.0) -> bool:
        """Toma un hueco, esperando hasta `wait` segundos a que se libere uno."""
        loop = asyncio.get_running_loop()
        end = loop.time() + wait
        while not self.try_acquire(key):
            if loop.time() >= end:
                return False
            await asyncio.sleep(POLL)
        return True

    def release(self, key: Hashable) -> None:
        self._used = max(0, self._used - 1)
        self._by_user[key] -= 1
        if self._by_user[key] <= 0:
            del self._by_user[key]

    @property
    def in_use(self) -> int:
        return self._used
