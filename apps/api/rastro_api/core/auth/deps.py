"""Dependencias FastAPI de autenticación y roles globales."""

from collections.abc import Callable, Coroutine
from typing import Annotated, Any

from fastapi import Depends, HTTPException, Request
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.auth import sessions
from rastro_api.db.base import get_db
from rastro_api.db.models import User
from rastro_api.settings import get_settings


def get_redis(request: Request) -> Redis:
    redis: Redis = request.app.state.redis
    return redis


DB = Annotated[AsyncSession, Depends(get_db)]
RedisDep = Annotated[Redis, Depends(get_redis)]


async def current_user(request: Request, db: DB, redis: RedisDep) -> User:
    token = request.cookies.get(sessions.COOKIE_NAME)
    s = get_settings()
    user_id = await sessions.lookup(redis, token, s.session_ttl_seconds, s.session_max_age_seconds)
    if user_id is None:
        raise HTTPException(401, "not_authenticated")
    user = await db.get(User, user_id)
    if user is None or user.disabled:
        await sessions.destroy(redis, token)
        raise HTTPException(401, "not_authenticated")
    return user


CurrentUser = Annotated[User, Depends(current_user)]


def require_roles(*roles: str) -> Callable[[User], Coroutine[Any, Any, User]]:
    async def checker(user: CurrentUser) -> User:
        if user.role not in roles:
            raise HTTPException(403, "forbidden")
        return user

    return checker


def client_ip(request: Request) -> str:
    """IP del cliente. Solo si RASTRO_TRUST_PROXY, se toma el último salto de X-Forwarded-For,
    que es el que añade caddy; los anteriores los controla el cliente y se ignoran."""
    fwd = request.headers.get("x-forwarded-for")
    if fwd and get_settings().trust_proxy:
        return fwd.split(",")[-1].strip()[:64]
    return request.client.host if request.client else "unknown"
