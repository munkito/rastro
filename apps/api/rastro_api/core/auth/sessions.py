"""Sesiones de servidor en Redis. La cookie lleva un token opaco; Redis guarda su hash.

- Caducidad deslizante (`ttl`) y vida absoluta máxima (`max_age`) desde `created`.
- `valid_after:<uid>` (sin TTL) invalida de golpe todas las sesiones anteriores a la marca,
  aunque el índice haya caducado: es lo que garantiza `destroy_all`.
- Cada sesión guarda `cv`, la versión de credenciales del usuario que leyó el login junto con el
  hash que verificó (`core/auth/credentials.py`). Quien la usa (`deps.session_user`) la rechaza si
  la del usuario ya es otra: cierra la carrera de un login con la contraseña vieja que termina
  después de la marca (F3 del escaneo CLAUDE-SECURITY-20261222-003033).
- El índice `usidx:<uid>` (sorted set por fecha de alta) sirve para limitar las sesiones
  por usuario y para borrar las claves al cerrar todas; no es la garantía de seguridad.
"""

import hashlib
import json
import secrets
import time
import uuid
from typing import NamedTuple

from redis.asyncio import Redis

from rastro_api.settings import get_settings

COOKIE_NAME = "rastro_session"
MAX_SESSIONS_PER_USER = 20


class SessionInfo(NamedTuple):
    user_id: uuid.UUID
    cv: int  # versión de credenciales al crearla; las anteriores a `cv` no existían (cuentan 0)


def _key(token: str) -> str:
    return "sess:" + hashlib.sha256(token.encode()).hexdigest()


def _user_index(user_id: uuid.UUID | str) -> str:
    return f"usidx:{user_id}"


def _valid_after(user_id: uuid.UUID | str) -> str:
    return f"valid_after:{user_id}"


async def valid_after_mark(redis: Redis, user_id: uuid.UUID | str) -> float | None:
    """La marca `valid_after` del usuario (segundos Unix), o None. Los tokens personales del MCP
    (F7) creados antes de ella tampoco valen."""
    raw = await redis.get(_valid_after(user_id))
    return float(raw) if raw is not None else None


def _decode(k: bytes | str) -> str:
    return k.decode() if isinstance(k, bytes) else k


async def _prune(redis: Redis, user_id: uuid.UUID) -> None:
    """Quita del índice las sesiones que ya no existen y expulsa las más antiguas."""
    index = _user_index(user_id)
    members = [_decode(m) for m in await redis.zrange(index, 0, -1)]
    if members:
        pipe = redis.pipeline(transaction=False)
        for m in members:
            pipe.exists(m)
        flags = await pipe.execute()
        dead = [m for m, f in zip(members, flags, strict=True) if not f]
        if dead:
            await redis.zrem(index, *dead)
    excess = await redis.zcard(index) - MAX_SESSIONS_PER_USER
    if excess > 0:
        oldest = [_decode(m) for m in await redis.zrange(index, 0, excess - 1)]
        if oldest:
            await redis.delete(*oldest)
            await redis.zrem(index, *oldest)


async def create(redis: Redis, user_id: uuid.UUID, ttl: int, max_age: int, *, cv: int) -> str:
    token = secrets.token_urlsafe(32)
    now = time.time()
    data = json.dumps({"user_id": str(user_id), "created": now, "cv": cv})
    pipe = redis.pipeline()
    pipe.set(_key(token), data, ex=min(ttl, max_age))
    pipe.zadd(_user_index(user_id), {_key(token): now})
    pipe.expire(_user_index(user_id), max_age)
    await pipe.execute()
    await _prune(redis, user_id)
    return token


async def lookup(
    redis: Redis, token: str | None, ttl: int, max_age: int, *, slide: bool = True
) -> SessionInfo | None:
    """El usuario de la sesión y su versión de credenciales, o None. La versión la compara quien
    tiene la fila del usuario (`deps.session_user`). Con `slide=False` (las comprobaciones
    periódicas de un WebSocket abierto) no se alarga la caducidad: un socket abierto no mantiene
    viva la sesión."""
    if not token or len(token) > 128:
        return None
    key = _key(token)
    raw = await redis.get(key)
    if raw is None:
        return None
    data = json.loads(raw)
    created = float(data.get("created", 0))
    mark = await redis.get(_valid_after(data["user_id"]))
    now = time.time()
    if now - created > max_age or (mark is not None and created < float(mark)):
        await redis.delete(key)
        return None
    info = SessionInfo(uuid.UUID(data["user_id"]), int(data.get("cv", 0)))
    if not slide:
        return info
    # Caducidad deslizante, sin pasar nunca de la vida absoluta.
    await redis.expire(key, max(1, min(ttl, int(created + max_age - now) + 1)))
    return info


async def destroy(redis: Redis, token: str | None) -> None:
    if token:
        await redis.delete(_key(token))


async def destroy_all(
    redis: Redis, user_id: uuid.UUID, keep: str | None = None, *, cv: int | None = None
) -> None:
    """Invalida todas las sesiones del usuario salvo, opcionalmente, la indicada (`keep`).

    Mueve la marca `valid_after` (la garantía) y borra las claves del índice (limpieza).
    La sesión conservada se renueva con `created` posterior a la marca para que siga valiendo, y
    con `cv`, la versión de credenciales nueva (obligatoria si hay `keep`).
    """
    if keep and cv is None:
        raise ValueError("destroy_all con keep necesita la versión de credenciales nueva (cv)")
    mark = time.time()
    await redis.set(_valid_after(user_id), repr(mark))
    keep_key = _key(keep) if keep else None
    if keep_key:
        raw = await redis.get(keep_key)
        if raw is not None and json.loads(raw).get("user_id") == str(user_id):
            renewed = max(time.time(), mark)
            data = json.dumps({"user_id": str(user_id), "created": renewed, "cv": cv})
            s = get_settings()
            await redis.set(
                keep_key, data, ex=min(s.session_ttl_seconds, s.session_max_age_seconds)
            )
            await redis.zadd(_user_index(user_id), {keep_key: renewed})
        else:
            keep_key = None
    members = [_decode(m) for m in await redis.zrange(_user_index(user_id), 0, -1)]
    doomed = [k for k in members if k != keep_key]
    if doomed:
        await redis.delete(*doomed)
        await redis.zrem(_user_index(user_id), *doomed)
