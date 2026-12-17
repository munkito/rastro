"""Sesiones de servidor en Redis. La cookie lleva un token opaco; Redis guarda su hash."""

import hashlib
import json
import secrets
import time
import uuid

from redis.asyncio import Redis

COOKIE_NAME = "rastro_session"


def _key(token: str) -> str:
    return "sess:" + hashlib.sha256(token.encode()).hexdigest()


def _user_index(user_id: uuid.UUID) -> str:
    return f"usess:{user_id}"


async def create(redis: Redis, user_id: uuid.UUID, ttl: int) -> str:
    token = secrets.token_urlsafe(32)
    data = json.dumps({"user_id": str(user_id), "created": int(time.time())})
    pipe = redis.pipeline()
    pipe.set(_key(token), data, ex=ttl)
    pipe.sadd(_user_index(user_id), _key(token))
    pipe.expire(_user_index(user_id), ttl)
    await pipe.execute()
    return token


async def lookup(redis: Redis, token: str | None, ttl: int) -> uuid.UUID | None:
    if not token or len(token) > 128:
        return None
    raw = await redis.get(_key(token))
    if raw is None:
        return None
    await redis.expire(_key(token), ttl)  # caducidad deslizante
    return uuid.UUID(json.loads(raw)["user_id"])


async def destroy(redis: Redis, token: str | None) -> None:
    if token:
        await redis.delete(_key(token))


async def destroy_all(redis: Redis, user_id: uuid.UUID, keep: str | None = None) -> None:
    """Invalida todas las sesiones del usuario salvo, opcionalmente, la indicada."""
    keys: set[bytes | str] = await redis.smembers(_user_index(user_id))  # type: ignore[misc]
    keep_key = _key(keep) if keep else None
    doomed = [k for k in keys if (k.decode() if isinstance(k, bytes) else k) != keep_key]
    if doomed:
        await redis.delete(*doomed)
        await redis.srem(_user_index(user_id), *doomed)  # type: ignore[misc]
