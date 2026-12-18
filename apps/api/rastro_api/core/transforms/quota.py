"""Cuotas diarias y mensuales (F2-07): contadores en Redis por ámbito (`user:<id>:<transform>`,
`key:<id>`), con caducidad. Se comprueba y se suma en un solo paso (Lua): un lote que no cabe
entero no gasta nada. Los días y los meses son de calendario en UTC.
"""

from dataclasses import dataclass
from datetime import UTC, datetime

from redis.asyncio import Redis

DAY_TTL = 2 * 86400
MONTH_TTL = 32 * 86400

# KEYS: día, mes. ARGV: cantidad, límite diario, límite mensual (-1 = sin límite), ttl día, ttl mes
_CONSUME = """
local n = tonumber(ARGV[1])
local d = tonumber(redis.call('GET', KEYS[1]) or '0')
local m = tonumber(redis.call('GET', KEYS[2]) or '0')
if tonumber(ARGV[2]) >= 0 and d + n > tonumber(ARGV[2]) then return {1, d} end
if tonumber(ARGV[3]) >= 0 and m + n > tonumber(ARGV[3]) then return {2, m} end
redis.call('INCRBY', KEYS[1], n)
redis.call('EXPIRE', KEYS[1], ARGV[4])
redis.call('INCRBY', KEYS[2], n)
redis.call('EXPIRE', KEYS[2], ARGV[5])
return {0, d + n}
"""


@dataclass
class QuotaExceeded(Exception):
    scope: str
    period: str  # "day" | "month"
    limit: int
    used: int


def _keys(scope: str, now: datetime) -> tuple[str, str]:
    now = now.astimezone(UTC)
    return f"quota:{scope}:d:{now:%Y%m%d}", f"quota:{scope}:m:{now:%Y%m}"


async def consume(
    redis: Redis,
    scope: str,
    *,
    daily: int | None,
    monthly: int | None,
    now: datetime | None = None,
    amount: int = 1,
) -> None:
    """Suma `amount` o lanza `QuotaExceeded` sin sumar nada."""
    day, month = _keys(scope, now or datetime.now(UTC))
    args = [amount, -1 if daily is None else daily, -1 if monthly is None else monthly]
    code, used = await redis.eval(  # type: ignore[misc]
        _CONSUME, 2, day, month, *(str(x) for x in (*args, DAY_TTL, MONTH_TTL))
    )
    if int(code) == 1:
        raise QuotaExceeded(scope, "day", int(daily or 0), int(used))
    if int(code) == 2:
        raise QuotaExceeded(scope, "month", int(monthly or 0), int(used))


async def usage(redis: Redis, scope: str, *, now: datetime | None = None) -> dict[str, int]:
    day, month = _keys(scope, now or datetime.now(UTC))
    d, m = await redis.mget(day, month)
    return {"day": int(d or 0), "month": int(m or 0)}
