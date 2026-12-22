"""Carreras entre el login o el alta de un token y el cambio de credenciales (F3 y F4 del escaneo
CLAUDE-SECURITY-20261222-003033; docs/api/F0.md «Versión de credenciales» y F7.md §1.4).

Las carreras se fuerzan con eventos, sin esperas: el login (o el alta del token) se para justo
después de leer la fila del usuario; mientras, la víctima cambia la contraseña, activa el MFA o
un admin la desactiva; luego se deja seguir. La sesión o el token resultantes no deben valer.
"""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

import pyotp
import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.agents import tokens
from rastro_api.db.agent_models import AgentToken
from rastro_api.db.base import get_engine
from rastro_api.db.models import User
from rastro_api.main import app
from rastro_api.routers import agent_tokens as agent_tokens_router
from rastro_api.routers import auth as auth_router
from tests.conftest import PASSWORD, Client, MakeClient, login, new_client

NEW_PASSWORD = "nueva-clave-larga-2"
TOKEN_BODY = {"name": "x", "scope": "read", "expires_in_days": 7, "current_password": PASSWORD}


class Gate:
    """Para la primera llamada envuelta hasta `release`; las demás pasan directas."""

    def __init__(self) -> None:
        self.entered = asyncio.Event()
        self.release = asyncio.Event()
        self.used = False

    def wrap(self, fn: Callable[..., Awaitable[Any]]) -> Callable[..., Awaitable[Any]]:
        async def gated(*args: Any, **kwargs: Any) -> Any:
            if not self.used:
                self.used = True
                self.entered.set()
                await self.release.wait()
            return await fn(*args, **kwargs)

        return gated


async def _race(gate: Gate, first: Awaitable[Any], meanwhile: Callable[[], Awaitable[None]]) -> Any:
    task = asyncio.ensure_future(first)
    await asyncio.wait_for(gate.entered.wait(), 10)
    await meanwhile()
    gate.release.set()
    return await asyncio.wait_for(task, 10)


async def _active_tokens(username: str) -> int:
    async with AsyncSession(get_engine()) as db:
        rows = await db.scalars(
            select(AgentToken)
            .join(User, User.id == AgentToken.user_id)
            .where(User.username == username, AgentToken.revoked_at.is_(None))
        )
        return len(rows.all())


async def _pending_mfa(c: Client) -> str:
    secret: str = (await c.post("/api/auth/mfa/setup", json={"password": PASSWORD})).json()[
        "secret"
    ]
    return secret


# --- F3: login frente a cambio de contraseña y activación del MFA -----------------------------


async def test_login_racing_password_change_gets_no_session(
    make_user: MakeClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    victim = await make_user("ana")
    gate = Gate()
    monkeypatch.setattr(
        auth_router, "verify_password_async", gate.wrap(auth_router.verify_password_async)
    )
    attacker = new_client()

    async def change() -> None:
        body = {"current_password": PASSWORD, "new_password": NEW_PASSWORD}
        assert (await victim.post("/api/auth/password", json=body)).status_code == 204

    login_body = {"username": "ana", "password": PASSWORD}
    r = await _race(gate, attacker.post("/api/auth/login", json=login_body), change)
    # el login leyó el hash viejo: puede responder 200, pero su sesión no debe servir
    if r.status_code == 200:
        assert (await attacker.get("/api/auth/me")).status_code == 401
    assert (await victim.get("/api/auth/me")).status_code == 200  # la de la víctima sigue


async def test_login_racing_mfa_enable_gets_no_session(
    make_user: MakeClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    victim = await make_user("ana")
    secret = await _pending_mfa(victim)
    gate = Gate()
    monkeypatch.setattr(
        auth_router, "verify_password_async", gate.wrap(auth_router.verify_password_async)
    )
    attacker = new_client()

    async def enable() -> None:
        r = await victim.post("/api/auth/mfa/enable", json={"totp": pyotp.TOTP(secret).now()})
        assert r.status_code == 204

    login_body = {"username": "ana", "password": PASSWORD}
    r = await _race(gate, attacker.post("/api/auth/login", json=login_body), enable)
    if r.status_code == 200:
        assert (await attacker.get("/api/auth/me")).status_code == 401
    assert (await victim.get("/api/auth/me")).status_code == 200


# --- F4: alta de un token frente a contraseña, MFA y desactivación ----------------------------


async def _token_race(
    attacker: Client, monkeypatch: pytest.MonkeyPatch, meanwhile: Callable[[], Awaitable[None]]
) -> None:
    gate = Gate()
    monkeypatch.setattr(
        agent_tokens_router, "reauth_with_mfa", gate.wrap(agent_tokens_router.reauth_with_mfa)
    )
    r = await _race(gate, attacker.post("/api/me/agent-tokens", json=TOKEN_BODY), meanwhile)
    assert (r.status_code, r.json()["detail"]) == (401, "not_authenticated"), r.text
    assert await _active_tokens("ana") == 0


async def test_token_racing_password_change_is_refused(
    make_user: MakeClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    victim = await make_user("ana")
    attacker = await login("ana")

    async def change() -> None:
        body = {"current_password": PASSWORD, "new_password": NEW_PASSWORD}
        assert (await victim.post("/api/auth/password", json=body)).status_code == 204

    await _token_race(attacker, monkeypatch, change)


async def test_token_racing_mfa_enable_is_refused(
    make_user: MakeClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    victim = await make_user("ana")
    secret = await _pending_mfa(victim)
    attacker = await login("ana")

    async def enable() -> None:
        r = await victim.post("/api/auth/mfa/enable", json={"totp": pyotp.TOTP(secret).now()})
        assert r.status_code == 204

    await _token_race(attacker, monkeypatch, enable)


async def test_token_racing_disable_and_reenable_is_refused(
    admin: Client, make_user: MakeClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    await make_user("ana")
    uid = (await (attacker := await login("ana")).get("/api/auth/me")).json()["id"]

    async def disable_and_reenable() -> None:
        for flag in (True, False):
            r = await admin.patch(f"/api/users/{uid}", json={"disabled": flag})
            assert r.status_code == 200

    await _token_race(attacker, monkeypatch, disable_and_reenable)


async def test_token_behind_the_credential_version_is_rejected(make_user: MakeClient) -> None:
    """Si el alta gana el cerrojo y el cambio llega después, el token nace con la versión vieja:
    `authenticate` lo rechaza aunque la revocación no lo hubiera visto."""
    await make_user("ana")
    async with AsyncSession(get_engine(), expire_on_commit=False) as db:
        user = await db.scalar(select(User).where(User.username == "ana"))
        assert user is not None
        created = await tokens.create(db, user, name="t", scope="read", days=7)
        await db.commit()
    async with AsyncSession(get_engine()) as db:
        assert await tokens.authenticate(db, app.state.redis, created.raw) is not None
        await db.execute(
            update(User)
            .where(User.username == "ana")
            .values(credential_version=User.credential_version + 1)
        )
        await db.commit()
    async with AsyncSession(get_engine()) as db:
        assert await tokens.authenticate(db, app.state.redis, created.raw) is None


async def test_role_change_bumps_version_and_kills_sessions(
    admin: Client, make_user: MakeClient
) -> None:
    c = await make_user("ana")
    uid = (await c.get("/api/auth/me")).json()["id"]
    assert (await admin.patch(f"/api/users/{uid}", json={"role": "viewer"})).status_code == 200
    assert (await c.get("/api/auth/me")).status_code == 401
    fresh = await login("ana")
    assert (await fresh.get("/api/auth/me")).status_code == 200


async def test_password_change_keeps_current_session(make_user: MakeClient) -> None:
    c = await make_user("ana")
    other = await login("ana")
    body = {"current_password": PASSWORD, "new_password": NEW_PASSWORD}
    assert (await c.post("/api/auth/password", json=body)).status_code == 204
    assert (await c.get("/api/auth/me")).status_code == 200
    assert (await other.get("/api/auth/me")).status_code == 401
