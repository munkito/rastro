"""Topes de WebSocket de ejecuciones (auditoría de seguridad, F12).

Cada WebSocket abierto tiene su propia suscripción pub/sub, que ocupa una conexión a Redis.
- Por usuario: un conjunto ordenado en Redis con una entrada por conexión y su caducidad. Vale
  con varios procesos de API, y si uno muere sin soltar sus entradas, caducan solas.
- Por proceso: un contador en memoria que limita las conexiones a Redis de este proceso.
"""

import time

from redis.asyncio import Redis

MAX_RUN_SOCKETS_PER_USER = 32  # el panel de la web sigue como mucho 30 ejecuciones
MAX_RUN_SOCKETS_PER_PROCESS = 512
LEASE_SECONDS = 90.0  # se renueva en cada comprobación de acceso (cada pocos segundos)

# Quita las caducadas, comprueba el tope y añade la nueva, todo de una vez.
_ACQUIRE = """
redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', ARGV[1])
if redis.call('ZCARD', KEYS[1]) >= tonumber(ARGV[2]) then return 0 end
redis.call('ZADD', KEYS[1], ARGV[3], ARGV[4])
redis.call('PEXPIRE', KEYS[1], ARGV[5])
return 1
"""

_active = 0


def _key(user_id: str) -> str:
    return f"wsruns:{user_id}"


async def acquire(
    redis: Redis,
    user_id: str,
    conn_id: str,
    *,
    limit: int | None = None,
    lease: float = LEASE_SECONDS,
) -> bool:
    """Reserva un sitio para `conn_id`; False si el usuario ya tiene `limit` abiertos."""
    now = time.time()
    cap = MAX_RUN_SOCKETS_PER_USER if limit is None else limit
    args = [str(now), str(cap), str(now + lease), conn_id, str(int(lease * 1000) + 1000)]
    got = await redis.eval(_ACQUIRE, 1, _key(user_id), *args)  # type: ignore[misc]
    return bool(got)


async def renew(redis: Redis, user_id: str, conn_id: str, *, lease: float = LEASE_SECONDS) -> None:
    key = _key(user_id)
    await redis.zadd(key, {conn_id: time.time() + lease}, xx=True)
    await redis.pexpire(key, int(lease * 1000) + 1000)


async def release(redis: Redis, user_id: str, conn_id: str) -> None:
    await redis.zrem(_key(user_id), conn_id)


def take_slot() -> bool:
    """Un sitio de este proceso; False si están todos ocupados."""
    global _active
    if _active >= MAX_RUN_SOCKETS_PER_PROCESS:
        return False
    _active += 1
    return True


def free_slot() -> None:
    global _active
    _active = max(0, _active - 1)
