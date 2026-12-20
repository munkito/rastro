"""Rate limit de los transforms: cubo de fichas con reservas y deuda acotada (F6 seg. F50).

El cubo es un singleton del proceso por `rate_key` (el id del transform), así que lo
comparten todos los usuarios. Para que uno solo no pueda dejarlo sin hueco para los demás:

- la espera de una reserva está acotada por `RATE_MAX_WAIT`: si el hueco libre queda más
  lejos, la petición falla enseguida con `RateLimitBusy` y **no** toma ficha (no hay deuda);
- una reserva que no llega a enviarse (la espera se cancela o vence el tiempo del job) se
  devuelve con `refund()`.

Decidido por Claude; revisable.
"""

from dataclasses import dataclass

__all__ = ["RATE_MAX_WAIT", "RateLimitBusy", "parse_rate"]

# Espera máxima (s) que una petición acepta para su ficha. Los transforms no pasan de 60 s
# de timeout, así que una espera mayor ya habría vencido: mejor fallar con un mensaje claro.
RATE_MAX_WAIT = 120.0

_UNITS = {"s": 1.0, "m": 60.0, "h": 3600.0}


class RateLimitBusy(Exception):
    """El límite de peticiones de la fuente está agotado y el próximo hueco queda lejos."""

    def __init__(self, wait: float) -> None:
        self.wait = wait
        super().__init__(f"límite de peticiones de la fuente agotado (hueco libre en {wait:.0f} s)")


def parse_rate(spec: str) -> tuple[int, float]:
    """`"20/s"` → `(20, 1.0)`; `"60/m"` → `(60, 60.0)`. ValueError si no es válido."""
    count, sep, unit = spec.partition("/")
    count, unit = count.strip(), unit.strip()
    if not sep or not count.isdigit() or unit not in _UNITS or int(count) < 1:
        raise ValueError(f"rate_limit no válido: {spec!r} (formato N/s, N/m o N/h)")
    return int(count), _UNITS[unit]


@dataclass
class TokenBucket:
    """Cubo de fichas con reservas: sin locks, porque reservar no tiene `await` en medio."""

    capacity: int
    period: float
    tokens: float
    last: float

    def reserve(self, now: float) -> float:
        """Toma una ficha y devuelve cuánto hay que esperar (0 si había).

        Si la espera pasara de `RATE_MAX_WAIT` no se toma la ficha y se lanza `RateLimitBusy`.
        """
        rate = self.capacity / self.period
        self.tokens = min(self.capacity, self.tokens + (now - self.last) * rate)
        self.last = now
        if self.tokens >= 1:
            self.tokens -= 1
            return 0.0
        wait = (1 - self.tokens) / rate
        if wait > RATE_MAX_WAIT:
            raise RateLimitBusy(wait)
        self.tokens -= 1
        return wait

    def refund(self) -> None:
        """Devuelve una reserva que no llegó a usarse."""
        self.tokens = min(float(self.capacity), self.tokens + 1)
