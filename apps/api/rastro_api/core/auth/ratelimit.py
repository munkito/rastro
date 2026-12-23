"""Límites de intentos en Redis: login por (usuario, IP) y por IP, re-autenticación y TOTP.

Cada intento se cuenta **antes** de mirar la BD o calcular el hash (INCR y se compara el
valor devuelto), así que una ráfaga concurrente no puede colarse entre comprobar y contar.
Un intento que sale bien devuelve su plaza (`release`), de modo que solo los fallos quedan.
"""

import ipaddress

from redis.asyncio import Redis

# Devuelve una plaza sin dejar contadores negativos ni claves sin caducidad.
_RELEASE = """
local v = tonumber(redis.call('GET', KEYS[1]) or '0')
if v > 0 then return redis.call('DECR', KEYS[1]) end
return 0
"""

REAUTH_MAX_FAILURES = 5
REAUTH_WINDOW = 300
TOTP_MAX_FAILURES = 5
TOTP_LOCK_SECONDS = 900
# Tope por usuario sin IP (escaneo F6b-3, F1): quien elige su IP de origen no reparte los intentos
# contra una cuenta en IP nuevas sin fin. Holgado (5 veces el del par) para que un tercero no
# bloquee la cuenta con poco esfuerzo.
USER_LIMIT_FACTOR = 5


def ip_bucket(ip: str) -> str:
    """IPv4 tal cual; IPv6 agrupada por su /64 (un cliente suele tener el prefijo entero)."""
    try:
        addr = ipaddress.ip_address(ip.strip())
    except ValueError:
        return ip[:64]
    if isinstance(addr, ipaddress.IPv6Address):
        if addr.ipv4_mapped:
            return str(addr.ipv4_mapped)
        return str(ipaddress.IPv6Network((addr, 64), strict=False))
    return str(addr)


def _norm(username: str) -> str:
    return username.strip().lower()[:64]


def login_keys(username: str, ip: str) -> tuple[str, str]:
    """(clave del par usuario-IP, clave de la IP)."""
    bucket = ip_bucket(ip)
    return f"rl:login:ui:{_norm(username)}|{bucket}", f"rl:login:ip:{bucket}"


async def _hit(redis: Redis, keys: tuple[str, ...], window: int) -> list[int]:
    pipe = redis.pipeline(transaction=True)
    for key in keys:
        pipe.incr(key)
        pipe.expire(key, window, nx=True)
    res = await pipe.execute()
    return [int(v) for v in res[0::2]]


async def _release(redis: Redis, key: str) -> None:
    await redis.eval(_RELEASE, 1, key)  # type: ignore[misc]


def _user_key(username: str) -> str:
    return f"rl:login:u:{_norm(username)}"


async def login_attempt(redis: Redis, username: str, ip: str, limit: int, window: int) -> bool:
    """Cuenta el intento. True si supera el límite del par (usuario, IP) o de la IP, o el del
    usuario en todas las IP (`USER_LIMIT_FACTOR` veces el límite)."""
    pair, ip_count, user = await _hit(
        redis, (*login_keys(username, ip), _user_key(username)), window
    )
    return pair > limit or ip_count > limit or user > limit * USER_LIMIT_FACTOR


async def login_release(redis: Redis, username: str, ip: str) -> None:
    """El intento no fue un fallo (p. ej. falta el TOTP): devuelve su plaza."""
    for key in (*login_keys(username, ip), _user_key(username)):
        await _release(redis, key)


async def login_success(redis: Redis, username: str, ip: str) -> None:
    """Login correcto: se borra el contador del par y se devuelve la plaza de la IP."""
    pair, ip_key = login_keys(username, ip)
    await redis.delete(pair, _user_key(username))
    await _release(redis, ip_key)


def _reauth_key(user_id: str) -> str:
    return f"rl:reauth:{user_id}"


async def reauth_attempt(redis: Redis, user_id: str) -> int:
    """Cuenta el intento de re-autenticación antes de verificar y devuelve su número."""
    return (await _hit(redis, (_reauth_key(user_id),), REAUTH_WINDOW))[0]


async def reauth_release(redis: Redis, user_id: str) -> None:
    """La contraseña era correcta: el intento no cuenta como fallo."""
    await _release(redis, _reauth_key(user_id))


def _totp_key(user_id: str) -> str:
    return f"rl:totp:{user_id}"


async def totp_attempt(redis: Redis, user_id: str) -> int:
    """Cuenta el intento de TOTP antes de comprobarlo y devuelve el número de intento."""
    return (await _hit(redis, (_totp_key(user_id),), TOTP_LOCK_SECONDS))[0]


async def totp_failed_lock(redis: Redis, user_id: str) -> None:
    """Al llegar al máximo, el bloqueo dura TOTP_LOCK_SECONDS desde el último fallo."""
    await redis.expire(_totp_key(user_id), TOTP_LOCK_SECONDS)


async def totp_success(redis: Redis, user_id: str) -> None:
    await redis.delete(_totp_key(user_id))


SEARCH_MAX_PER_MINUTE = 30
SEARCH_WINDOW = 60


async def search_attempt(redis: Redis, user_id: str) -> bool:
    """Cuenta una búsqueda global. True si el usuario pasa de 30 en el último minuto."""
    key = f"rl:search:{user_id}"
    return (await _hit(redis, (key,), SEARCH_WINDOW))[0] > SEARCH_MAX_PER_MINUTE


async def hit_window(redis: Redis, key: str, window: int) -> int:
    """Cuenta un intento en una ventana fija de `window` segundos y devuelve cuántos lleva."""
    return (await _hit(redis, (key,), window))[0]
