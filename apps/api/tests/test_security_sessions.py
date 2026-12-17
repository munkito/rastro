"""Auditoría de seguridad de F0: MFA con re-autenticación, límites de la contraseña actual,
invalidación real de sesiones, vida máxima y tope de sesiones por usuario.

Hallazgos F2, F3, F4 y F9 (docs/CHANGELOG.md, «Seguridad (auditoría de F0)»).
"""

import hashlib
import json
import time

import pyotp
import pytest
from sqlalchemy import select

from rastro_api.cli import main as cli_main
from rastro_api.cli import reset_mfa
from rastro_api.core.auth import sessions
from rastro_api.db.base import get_db
from rastro_api.db.models import User
from rastro_api.main import app
from rastro_api.settings import get_settings
from tests.conftest import PASSWORD, AuditReader, Client, MakeClient, login

NEW_PASSWORD = "nueva-clave-larga-2"


def cookie_of(c: Client) -> str:
    value = c.cookies.get("rastro_session")
    assert value
    return value


async def me_status(c: Client) -> int:
    return (await c.get("/api/auth/me")).status_code


# --- F2: el MFA pide la contraseña; reset por CLI; vida absoluta ------------------------------


async def test_mfa_setup_requires_current_password(
    make_user: MakeClient, audit_log: AuditReader
) -> None:
    c = await make_user("ana")
    assert (await c.post("/api/auth/mfa/setup")).status_code == 422
    bad = await c.post("/api/auth/mfa/setup", json={"password": "no-es-la-buena-1"})
    assert bad.status_code == 401 and bad.json() == {"detail": "invalid_credentials"}
    assert await me_status(c) == 200, "un fallo suelto no debe cerrar la sesión"
    ok = await c.post("/api/auth/mfa/setup", json={"password": PASSWORD})
    assert ok.status_code == 200 and ok.json()["secret"]
    es = await audit_log(action="auth.reauth_failed")
    assert len(es) == 1 and es[0]["actor"] == "ana"


async def test_cli_reset_mfa(make_user: MakeClient, audit_log: AuditReader) -> None:
    c = await make_user("ana")
    secret = (await c.post("/api/auth/mfa/setup", json={"password": PASSWORD})).json()["secret"]
    r = await c.post("/api/auth/mfa/enable", json={"totp": pyotp.TOTP(secret).now()})
    assert r.status_code == 204
    other = await login("ana", totp=pyotp.TOTP(secret).at(time.time() + 30))
    async for db in get_db():
        assert await reset_mfa(db, app.state.redis, "ana")
        assert not await reset_mfa(db, app.state.redis, "nadie")
        user = await db.scalar(select(User).where(User.username == "ana"))
        assert user and user.mfa_secret is None and user.mfa_pending_secret is None
    assert await me_status(c) == 401 and await me_status(other) == 401
    fresh = await login("ana")  # entra sin TOTP
    assert (await fresh.get("/api/auth/me")).json()["mfa_enabled"] is False
    es = await audit_log(action="auth.mfa_reset")
    assert [(e["actor"], e["actor_kind"], e["target"]) for e in es] == [("cli", "system", "ana")]


def test_cli_usage_errors() -> None:
    for argv in ([], ["reset-mfa"], ["borrar", "ana"], ["reset-mfa", "a", "b"]):
        with pytest.raises(SystemExit):
            cli_main(argv)


async def test_session_absolute_max_age(make_user: MakeClient) -> None:
    c = await make_user("ana")
    key = "sess:" + hashlib.sha256(cookie_of(c).encode()).hexdigest()
    data = json.loads(await app.state.redis.get(key))
    data["created"] = time.time() - get_settings().session_max_age_seconds - 1
    await app.state.redis.set(key, json.dumps(data), ex=3600)
    assert await me_status(c) == 401, "una sesión usada sin parar vive más de la vida máxima"
    assert await app.state.redis.get(key) is None


async def test_sliding_ttl_never_passes_max_age(
    make_user: MakeClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "session_max_age_seconds", 100)
    c = await make_user("ana")
    key = "sess:" + hashlib.sha256(cookie_of(c).encode()).hexdigest()
    assert await me_status(c) == 200
    assert 0 < await app.state.redis.ttl(key) <= 101


# --- F3: límite y auditoría de la contraseña actual -------------------------------------------


async def test_current_password_failures_are_limited(
    make_user: MakeClient, audit_log: AuditReader
) -> None:
    c = await make_user("bea")
    spare = await login("bea")
    body = {"current_password": "no-es-la-buena-1", "new_password": NEW_PASSWORD}
    for _ in range(4):
        r = await c.post("/api/auth/password", json=body)
        assert r.status_code == 400 and r.json()["detail"] == "invalid_credentials"
    # El 5.º fallo (aquí por mfa/setup: comparten límite) cierra la sesión actual.
    r = await c.post("/api/auth/mfa/setup", json={"password": "no-es-la-buena-1"})
    assert r.status_code == 401
    assert await me_status(c) == 401
    # Desde otra sesión, incluso con la contraseña buena: 429 durante la ventana.
    good = {"current_password": PASSWORD, "new_password": NEW_PASSWORD}
    assert (await spare.post("/api/auth/password", json=good)).status_code == 429
    es = await audit_log(action="auth.reauth_failed")
    assert len(es) == 5 and all(e["actor"] == "bea" for e in es)
    assert es[0]["details"]["session_closed"] is True  # la más reciente primero
    assert "no-es-la-buena-1" not in str(es)


async def test_correct_password_does_not_count(make_user: MakeClient) -> None:
    c = await make_user("bea")
    pw = PASSWORD
    for i in range(6):
        new = f"{NEW_PASSWORD}-{i}"
        r = await c.post("/api/auth/password", json={"current_password": pw, "new_password": new})
        assert r.status_code == 204
        pw = new


# --- F4: destroy_all no depende del índice ----------------------------------------------------


async def test_password_change_kills_sessions_missing_from_index(make_user: MakeClient) -> None:
    stolen = await make_user("caro")
    uid = (await stolen.get("/api/auth/me")).json()["id"]
    # El índice caduca (p. ej. 12 h sin logins) mientras la sesión robada se sigue usando.
    await app.state.redis.delete(f"usidx:{uid}")
    victim = await login("caro")
    r = await victim.post(
        "/api/auth/password", json={"current_password": PASSWORD, "new_password": NEW_PASSWORD}
    )
    assert r.status_code == 204
    assert await me_status(stolen) == 401
    assert await me_status(victim) == 200, "la sesión conservada debe seguir valiendo"
    assert await me_status(victim) == 200


async def test_mfa_enable_kills_sessions_missing_from_index(make_user: MakeClient) -> None:
    stolen = await make_user("caro")
    uid = (await stolen.get("/api/auth/me")).json()["id"]
    await app.state.redis.delete(f"usidx:{uid}")
    victim = await login("caro")
    secret = (await victim.post("/api/auth/mfa/setup", json={"password": PASSWORD})).json()
    r = await victim.post("/api/auth/mfa/enable", json={"totp": pyotp.TOTP(secret["secret"]).now()})
    assert r.status_code == 204
    assert await me_status(stolen) == 401 and await me_status(victim) == 200


async def test_disable_then_enable_does_not_revive_sessions(
    admin: Client, make_user: MakeClient
) -> None:
    c = await make_user("dani")
    uid = (await c.get("/api/auth/me")).json()["id"]
    await app.state.redis.delete(f"usidx:{uid}")
    assert (await admin.patch(f"/api/users/{uid}", json={"disabled": True})).status_code == 200
    assert (await admin.patch(f"/api/users/{uid}", json={"disabled": False})).status_code == 200
    assert await me_status(c) == 401
    assert await me_status(await login("dani")) == 200


# --- F9: como mucho 20 sesiones por usuario ----------------------------------------------------


async def test_sessions_per_user_are_capped(make_user: MakeClient) -> None:
    first = await make_user("eva")
    uid = (await first.get("/api/auth/me")).json()["id"]
    clients = [first] + [await login("eva") for _ in range(sessions.MAX_SESSIONS_PER_USER + 4)]
    statuses = [await me_status(c) for c in clients]
    assert statuses[:5] == [401] * 5, "no se expulsaron las sesiones más antiguas"
    assert statuses[5:] == [200] * sessions.MAX_SESSIONS_PER_USER
    assert await app.state.redis.zcard(f"usidx:{uid}") == sessions.MAX_SESSIONS_PER_USER


async def test_index_prunes_dead_sessions(make_user: MakeClient) -> None:
    c = await make_user("eva")
    uid = (await c.get("/api/auth/me")).json()["id"]
    await c.post("/api/auth/logout")
    await login("eva")
    members = await app.state.redis.zrange(f"usidx:{uid}", 0, -1)
    assert len(members) == 1 and await app.state.redis.exists(*members) == 1
