"""Topes del agente (F7; F7-PLAN §1.6; docs/api/F7-mcp.md §5).

Contadores en Redis de ventana fija (INCR y caducidad al primer uso), como las cuotas: por
token (llamadas y escrituras por minuto) y por IP (fallos de autenticación, que se miran antes
de tocar la BD). Las solicitudes pendientes por token y por usuario se cuentan en la BD
(`agent_requests`, índices parciales de pendientes) con los topes de aquí.
"""

import uuid

from redis.asyncio import Redis

from rastro_api.core.auth.ratelimit import ip_bucket
from rastro_api.settings import get_settings

WINDOW = 60  # segundos
AUTH_FAILURES_PER_MIN = 10
MAX_PENDING_PER_USER = 20  # por token: RASTRO_AGENT_MAX_PENDING (5)
MAX_ENTITIES_PER_PROPOSAL = 100  # run_transform y run_machine
MAX_ENTITIES_PER_ADD = 500  # add_entities
EXPORT_INLINE_MAX_BYTES = 1024 * 1024  # export_graph en línea
TEXT_MAX_CHARS = 2000  # cada texto de entidad en una salida


class RateLimited(Exception):
    """Tope por token superado; `retry_after` en segundos."""

    code = "rate_limited"

    def __init__(self, retry_after: int) -> None:
        super().__init__(self.code)
        self.retry_after = retry_after


async def _hit(redis: Redis, key: str) -> tuple[int, int]:
    """Cuenta un uso. Devuelve (usos en la ventana, segundos que le quedan)."""
    pipe = redis.pipeline(transaction=True)
    pipe.incr(key)
    pipe.expire(key, WINDOW, nx=True)
    pipe.ttl(key)
    count, _, ttl = await pipe.execute()
    return int(count), max(1, int(ttl))


async def check_call(redis: Redis, token_id: uuid.UUID, *, write: bool = False) -> None:
    """Cuenta una llamada del token (y, si escribe o propone, también en el tope de escrituras).
    `RateLimited` si pasa de `RASTRO_AGENT_RATE_PER_MIN` o `RASTRO_AGENT_WRITE_RATE_PER_MIN`."""
    s = get_settings()
    count, ttl = await _hit(redis, f"rl:agent:call:{token_id}")
    if count > s.agent_rate_per_min:
        raise RateLimited(ttl)
    if write:
        count, ttl = await _hit(redis, f"rl:agent:write:{token_id}")
        if count > s.agent_write_rate_per_min:
            raise RateLimited(ttl)


def _auth_key(ip: str) -> str:
    return f"rl:agent:authfail:{ip_bucket(ip)}"


async def ip_blocked(redis: Redis, ip: str) -> bool:
    """La IP (su bloque /64 en IPv6) ya falló 10 veces en el último minuto: 429 sin mirar la BD."""
    raw = await redis.get(_auth_key(ip))
    return raw is not None and int(raw) >= AUTH_FAILURES_PER_MIN


async def auth_failed(redis: Redis, ip: str) -> int:
    """Cuenta un fallo de autenticación de la IP y devuelve cuántos lleva en la ventana."""
    return (await _hit(redis, _auth_key(ip)))[0]


async def should_audit_auth_failure(redis: Redis, ip: str) -> bool:
    """True como mucho una vez por minuto e IP: `agent.auth_failed` no inunda la auditoría."""
    return bool(await redis.set(f"agent:authfail_audit:{ip_bucket(ip)}", "1", ex=WINDOW, nx=True))
