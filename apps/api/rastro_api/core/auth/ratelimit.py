"""Límite de intentos fallidos de login por usuario y por IP."""

from redis.asyncio import Redis


def _keys(username: str, ip: str) -> list[str]:
    return [f"rl:login:u:{username.lower()[:64]}", f"rl:login:ip:{ip}"]


async def is_blocked(redis: Redis, username: str, ip: str, limit: int) -> bool:
    values = await redis.mget(_keys(username, ip))
    return any(v is not None and int(v) >= limit for v in values)


async def record_failure(redis: Redis, username: str, ip: str, window: int) -> None:
    pipe = redis.pipeline()
    for key in _keys(username, ip):
        pipe.incr(key)
        pipe.expire(key, window, nx=True)
    await pipe.execute()


async def reset_user(redis: Redis, username: str) -> None:
    await redis.delete(f"rl:login:u:{username.lower()[:64]}")
