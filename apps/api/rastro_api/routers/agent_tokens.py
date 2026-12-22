"""Tokens personales del MCP (F7; docs/api/F7.md §1): `/api/me/agent-tokens` (los propios) y
`/api/admin/agent-tokens` (solo `admin`), sobre `core/agents/tokens.py`. Crear pide la
contraseña actual y, con MFA, un código TOTP (`reauth_with_mfa`); el token sale una sola vez."""

import uuid
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import Field
from sqlalchemy import select

from rastro_api.core.agents import tokens
from rastro_api.core.auth.deps import DB, CurrentUser, RedisDep, require_roles
from rastro_api.core.cases.access import parse_id
from rastro_api.db.agent_models import AgentToken
from rastro_api.db.models import User
from rastro_api.routers.auth import reauth_with_mfa
from rastro_api.schemas import Strict
from rastro_api.settings import get_settings

router = APIRouter(prefix="/api", tags=["agents"])
Admin = Annotated[User, Depends(require_roles("admin"))]
ADMIN_LIST_MAX = 500
STATUSES = ("active", "expired", "revoked")


class TokenIn(Strict):
    name: str = Field(min_length=1, max_length=64)
    scope: Literal["read", "read_write"]
    expires_in_days: int = 30
    current_password: str = Field(max_length=4096)
    totp: str | None = Field(default=None, max_length=16)  # obligatorio si el usuario tiene MFA


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def token_out(t: AgentToken, now: datetime | None = None) -> dict[str, Any]:
    return {
        "id": str(t.id), "name": t.name, "prefix": t.prefix, "scope": t.scope,
        "status": tokens.status_of(t, now), "expires_at": _iso(t.expires_at),
        "created_at": _iso(t.created_at), "last_used_at": _iso(t.last_used_at),
        "last_used_ip": t.last_used_ip, "revoked_at": _iso(t.revoked_at),
        "revoked_reason": t.revoked_reason,
    }  # fmt: skip


@router.get("/me/agent-tokens")
async def my_tokens(user: CurrentUser, db: DB) -> dict[str, Any]:
    """Los tokens del usuario (los activos y los revocados o caducados recientes, acotados:
    `tokens.listed`) y si el servidor MCP está encendido (`RASTRO_MCP_ENABLED`): con él apagado,
    la web avisa y no deja crear tokens (que no servirían de nada)."""
    rows = await tokens.listed(db, user.id)
    now = datetime.now(UTC)
    return {"items": [token_out(t, now) for t in rows],
            "mcp_enabled": get_settings().mcp_enabled}  # fmt: skip


@router.post("/me/agent-tokens", status_code=201)
async def create_token(
    body: TokenIn, request: Request, user: CurrentUser, db: DB, redis: RedisDep
) -> Any:
    await reauth_with_mfa(request, user, db, redis, body.current_password, body.totp)
    try:
        created = await tokens.create(
            db, user, name=body.name, scope=body.scope, days=body.expires_in_days
        )
    except tokens.TokenError as exc:
        status = {"too_many_tokens": 409, "not_authenticated": 401}.get(exc.code, 422)
        return JSONResponse({"detail": exc.code}, status_code=status)
    await db.commit()
    out = token_out(created.token) | {"token": created.raw}
    return JSONResponse(out, status_code=201, headers={"Cache-Control": "no-store"})


async def _revoke(db: DB, token: AgentToken, actor: User, reason: str) -> Response:
    await tokens.revoke(db, token, actor=actor.username, reason=reason)
    await db.commit()
    return Response(status_code=204)


@router.delete("/me/agent-tokens/{token_id}", status_code=204)
async def revoke_mine(token_id: str, user: CurrentUser, db: DB) -> Response:
    token = await db.scalar(
        select(AgentToken)
        .where(AgentToken.id == parse_id(token_id), AgentToken.user_id == user.id)
        .with_for_update()
    )
    if token is None:
        raise HTTPException(404, "not_found")
    return await _revoke(db, token, user, "user")


@router.get("/admin/agent-tokens")
async def all_tokens(
    _: Admin,
    db: DB,
    user_id: Annotated[uuid.UUID | None, Query()] = None,
    status: Annotated[str | None, Query(max_length=16)] = None,
) -> Any:
    if status is not None and status not in STATUSES:
        return JSONResponse({"detail": "invalid_status"}, status_code=422)
    now = datetime.now(UTC)
    stmt = select(AgentToken, User.username).join(User, User.id == AgentToken.user_id)
    if user_id is not None:
        stmt = stmt.where(AgentToken.user_id == user_id)
    if status == "revoked":
        stmt = stmt.where(AgentToken.revoked_at.is_not(None))
    elif status == "expired":
        stmt = stmt.where(AgentToken.revoked_at.is_(None), AgentToken.expires_at <= now)
    elif status == "active":
        stmt = stmt.where(AgentToken.revoked_at.is_(None), AgentToken.expires_at > now)
    stmt = stmt.order_by(AgentToken.created_at.desc(), AgentToken.id.desc()).limit(ADMIN_LIST_MAX)
    return [
        token_out(t, now) | {"user": {"id": str(t.user_id), "username": name}}
        for t, name in (await db.execute(stmt)).all()
    ]


@router.delete("/admin/agent-tokens/{token_id}", status_code=204)
async def revoke_any(token_id: str, admin: Admin, db: DB) -> Response:
    token = await db.scalar(
        select(AgentToken).where(AgentToken.id == parse_id(token_id)).with_for_update()
    )
    if token is None:
        raise HTTPException(404, "not_found")
    return await _revoke(db, token, admin, "admin")
