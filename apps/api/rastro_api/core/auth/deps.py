"""Dependencias FastAPI de autenticación y roles globales."""

import ipaddress
from collections.abc import Callable, Coroutine
from typing import Annotated, Any

from fastapi import Depends, HTTPException, Request
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.auth import sessions
from rastro_api.db.base import get_db
from rastro_api.db.models import User
from rastro_api.settings import IPNetwork, get_settings


def get_redis(request: Request) -> Redis:
    redis: Redis = request.app.state.redis
    return redis


DB = Annotated[AsyncSession, Depends(get_db)]
RedisDep = Annotated[Redis, Depends(get_redis)]


async def session_user(
    db: AsyncSession, redis: Redis, token: str | None, *, slide: bool = True
) -> User | None:
    """El usuario activo de la sesión, o None. La sesión no vale (y se borra) si el usuario no
    existe, está desactivado o su versión de credenciales ya no es la que leyó el login."""
    s = get_settings()
    info = await sessions.lookup(
        redis, token, s.session_ttl_seconds, s.session_max_age_seconds, slide=slide
    )
    if info is None:
        return None
    user = await db.get(User, info.user_id)
    if user is None or user.disabled or user.credential_version != info.cv:
        await sessions.destroy(redis, token)
        return None
    return user


async def current_user(request: Request, db: DB, redis: RedisDep) -> User:
    user = await session_user(db, redis, request.cookies.get(sessions.COOKIE_NAME))
    if user is None:
        raise HTTPException(401, "not_authenticated")
    return user


CurrentUser = Annotated[User, Depends(current_user)]


def require_roles(*roles: str) -> Callable[[User], Coroutine[Any, Any, User]]:
    async def checker(user: CurrentUser) -> User:
        if user.role not in roles:
            raise HTTPException(403, "forbidden")
        return user

    return checker


def _peer_trusted(peer: str, nets: tuple[IPNetwork, ...]) -> bool:
    try:
        addr = ipaddress.ip_address(peer)
    except ValueError:
        return False
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped:
        addr = addr.ipv4_mapped
    return any(addr in n for n in nets)


def client_ip(request: Request) -> str:
    """IP del cliente. Con RASTRO_TRUST_PROXY y solo si el peer TCP directo está en
    RASTRO_TRUSTED_PROXIES (la red de Caddy), se toma el último salto de X-Forwarded-For, que es
    el que añade caddy; los anteriores los controla el cliente. Cualquier otro peer no elige su
    IP: se usa la del socket (uvicorn arranca sin `--proxy-headers`, así que es la real)."""
    peer = request.client.host if request.client else "unknown"
    s = get_settings()
    fwd = request.headers.get("x-forwarded-for")
    if fwd and s.trust_proxy and _peer_trusted(peer, s.trusted_proxies):
        last = fwd.split(",")[-1].strip()[:64]
        try:  # solo una IP (escaneo F6b-3, F1): otro texto no llega a límites ni auditoría
            return str(ipaddress.ip_address(last))
        except ValueError:
            return peer
    return peer
