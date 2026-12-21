"""Autenticación de `/mcp` (F7-PLAN §1.1, §1.2 y §5.1; docs/api/F7-mcp.md §1).

`BearerAuth` envuelve la app Streamable HTTP del SDK. Por orden:

1. `Host` y `Origin` (protección de DNS rebinding del SDK): `421` o `403` antes de nada más;
2. la IP (su bloque /64) que ya falló 10 veces en un minuto: `429`, **sin mirar la BD**;
3. solo `Authorization: Bearer rst_pat_…`; las cookies se ignoran (y se quitan de la petición).
   Cualquier fallo da el mismo `401` `{"error": "invalid_token"}` y cuenta para el límite por IP;
   `agent.auth_failed` se audita como mucho una vez por minuto e IP, sin el token.

Si vale, deja un `AuthInfo` (solo ids y alcance, sin objetos de la BD) en el `state` de la
petición: el envoltorio de herramientas lo lee de `ctx.request` y vuelve a cargar el usuario en
cada llamada. Fuera de HTTP (cliente en proceso: pruebas y, en el futuro, el asistente de la
interfaz), `acting_as()` lo pone en un `ContextVar`.
"""

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from mcp.server.transport_security import TransportSecurityMiddleware, TransportSecuritySettings
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from rastro_api.core.agents import limits
from rastro_api.core.agents.principal import Principal
from rastro_api.core.agents.tokens import authenticate, is_well_formed
from rastro_api.core.audit.log import record
from rastro_api.core.auth.deps import client_ip
from rastro_api.db.base import get_engine

STATE_KEY = "rastro_mcp_auth"


@dataclass(frozen=True, slots=True)
class AuthInfo:
    """Quién llama: el token y su dueño (el rol se vuelve a leer en cada llamada)."""

    token_id: uuid.UUID
    token_name: str
    user_id: uuid.UUID
    scope: str

    @classmethod
    def of(cls, p: Principal) -> "AuthInfo":
        return cls(p.token.id, p.token.name, p.user.id, p.scope)


_in_process: ContextVar[AuthInfo | None] = ContextVar("rastro_mcp_in_process", default=None)


@contextmanager
def acting_as(info: AuthInfo) -> Iterator[None]:
    """Para un cliente MCP en el mismo proceso (sin HTTP): las llamadas hechas dentro son de
    `info`. Las tareas que se creen dentro heredan el contexto."""
    reset = _in_process.set(info)
    try:
        yield
    finally:
        _in_process.reset(reset)


def auth_of(request: Any) -> AuthInfo | None:
    """El `AuthInfo` que dejó `BearerAuth` en la petición HTTP o, sin petición, el de
    `acting_as`. Una petición HTTP sin él no vale: nunca se mira el `ContextVar` en ese caso."""
    if request is not None:
        state = getattr(request, "scope", {}).get("state") or {}
        info = state.get(STATE_KEY)
        return info if isinstance(info, AuthInfo) else None
    return _in_process.get()


def security_settings(public_url: str, allowed_origins: list[str]) -> TransportSecuritySettings:
    """Solo el host de `RASTRO_PUBLIC_URL` (con o sin puerto) y los orígenes configurados."""
    parts = urlsplit(public_url)
    host = (parts.hostname or "").lower()
    netloc = parts.netloc.rsplit("@", 1)[-1].lower()
    if ":" in host:  # IPv6
        host = f"[{host}]"
    hosts = sorted({host, netloc, f"{host}:*"} - {"", ":*"})
    return TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=hosts,
        allowed_origins=list(allowed_origins),
    )


def _bearer(values: list[str]) -> tuple[str | None, str]:
    """(token, motivo si falta o está mal formado)."""
    if not values:
        return None, "missing"
    if len(values) > 1:
        return None, "malformed"
    scheme, _, raw = values[0].strip().partition(" ")
    raw = raw.strip()
    if scheme.lower() != "bearer" or not is_well_formed(raw):
        return None, "malformed"
    return raw, "invalid"


def _deny(status: int, error: str, **headers: str) -> JSONResponse:
    return JSONResponse({"error": error}, status_code=status, headers=headers)


class BearerAuth:
    def __init__(self, app: ASGIApp, state: Any, security: TransportSecuritySettings) -> None:
        self.app = app
        self.state = state
        self.security = TransportSecurityMiddleware(security)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request = Request(scope)
        refusal = await self.security.validate_request(request, is_post=False)
        if refusal is not None:
            await refusal(scope, receive, send)
            return
        redis = self.state.redis
        ip = client_ip(request)
        if await limits.ip_blocked(redis, ip):
            await _deny(429, "rate_limited", **{"Retry-After": str(limits.WINDOW)})(
                scope, receive, send
            )
            return
        raw, reason = _bearer(request.headers.getlist("authorization"))
        info = await self._authenticate(raw, ip) if raw is not None else None
        if info is None:
            await self._failed(ip, reason)
            await _deny(401, "invalid_token", **{"WWW-Authenticate": "Bearer"})(
                scope, receive, send
            )
            return
        inner = dict(scope)
        # una sesión web nunca habla MCP: la cookie no pasa del borde
        inner["headers"] = [(k, v) for k, v in scope["headers"] if k.lower() != b"cookie"]
        inner["state"] = {**(scope.get("state") or {}), STATE_KEY: info}
        await self.app(inner, receive, send)

    async def _authenticate(self, raw: str, ip: str) -> AuthInfo | None:
        async with AsyncSession(get_engine(), expire_on_commit=False) as db:
            principal = await authenticate(db, self.state.redis, raw, ip=ip)
            if principal is None:
                return None
            await db.commit()  # `last_used_*`, como mucho una vez por minuto
            return AuthInfo.of(principal)

    async def _failed(self, ip: str, reason: str) -> None:
        redis = self.state.redis
        await limits.auth_failed(redis, ip)
        if not await limits.should_audit_auth_failure(redis, ip):
            return
        async with AsyncSession(get_engine()) as db:
            record(
                db,
                actor="unknown",
                actor_kind="system",
                action="agent.auth_failed",
                details={"ip": ip, "reason": reason},
            )
            await db.commit()
