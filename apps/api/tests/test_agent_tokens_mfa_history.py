"""Alta de tokens con MFA (F13) y lista acotada (F5) del escaneo CLAUDE-SECURITY-20261222-003033
(docs/api/F7.md §1.2)."""

import time
from datetime import UTC, datetime, timedelta

import pyotp
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.agents import tokens
from rastro_api.db.agent_models import AgentToken
from rastro_api.db.base import get_engine
from rastro_api.db.models import User
from tests.conftest import PASSWORD, AuditReader, Client, MakeClient

BODY = {"name": "x", "scope": "read", "expires_in_days": 7, "current_password": PASSWORD}


async def _with_mfa(make_user: MakeClient) -> tuple[Client, str]:
    c = await make_user("mia")
    secret: str = (await c.post("/api/auth/mfa/setup", json={"password": PASSWORD})).json()[
        "secret"
    ]
    r = await c.post("/api/auth/mfa/enable", json={"totp": pyotp.TOTP(secret).now()})
    assert r.status_code == 204
    return c, secret


async def _count(c: Client) -> int:
    return len((await c.get("/api/me/agent-tokens")).json()["items"])


# --- F13: con MFA, el alta pide también el código TOTP ----------------------------------------


async def test_mfa_user_without_totp_gets_mfa_required(make_user: MakeClient) -> None:
    c, _ = await _with_mfa(make_user)
    r = await c.post("/api/me/agent-tokens", json=BODY)
    assert (r.status_code, r.json()["detail"]) == (403, "mfa_required")
    assert await _count(c) == 0


async def test_mfa_user_bad_totp_is_refused_and_audited(
    make_user: MakeClient, audit_log: AuditReader
) -> None:
    c, _ = await _with_mfa(make_user)
    r = await c.post("/api/me/agent-tokens", json=BODY | {"totp": "000000"})
    assert (r.status_code, r.json()["detail"]) == (403, "invalid_totp")
    assert await _count(c) == 0
    assert len(await audit_log(action="auth.reauth_failed")) == 1


async def test_mfa_user_bad_password_with_good_totp_is_invalid_credentials(
    make_user: MakeClient,
) -> None:
    c, secret = await _with_mfa(make_user)
    code = pyotp.TOTP(secret).at(time.time() + 30)
    r = await c.post(
        "/api/me/agent-tokens", json=BODY | {"current_password": "mala-clave-123", "totp": code}
    )
    assert (r.status_code, r.json()["detail"]) == (403, "invalid_credentials")


async def test_mfa_user_good_totp_creates_once_and_replay_fails(make_user: MakeClient) -> None:
    c, secret = await _with_mfa(make_user)
    code = pyotp.TOTP(secret).at(time.time() + 30)  # el de ahora ya lo gastó mfa/enable
    r = await c.post("/api/me/agent-tokens", json=BODY | {"totp": code})
    assert r.status_code == 201, r.text
    again = await c.post("/api/me/agent-tokens", json=BODY | {"totp": code})
    assert (again.status_code, again.json()["detail"]) == (403, "invalid_totp")
    assert await _count(c) == 1


async def test_totp_failures_share_the_login_totp_lock(make_user: MakeClient) -> None:
    c, secret = await _with_mfa(make_user)
    for _ in range(5):
        r = await c.post("/api/me/agent-tokens", json=BODY | {"totp": "000000"})
        assert r.json()["detail"] == "invalid_totp"
    good = pyotp.TOTP(secret).at(time.time() + 30)
    r = await c.post("/api/me/agent-tokens", json=BODY | {"totp": good})
    assert (r.status_code, r.json()["detail"]) == (429, "rate_limited")


async def test_user_without_mfa_needs_no_totp(make_user: MakeClient) -> None:
    c = await make_user("ana")
    assert (await c.post("/api/me/agent-tokens", json=BODY)).status_code == 201
    r = await c.post("/api/me/agent-tokens", json=BODY | {"totp": "123456"})
    assert r.status_code == 201  # sin MFA el código se ignora


async def test_malformed_totp_is_a_shape_error(make_user: MakeClient) -> None:
    c, _ = await _with_mfa(make_user)
    r = await c.post("/api/me/agent-tokens", json=BODY | {"totp": "x" * 100})
    assert r.status_code == 422


# --- F5: la lista son los activos y, de los demás, los de los últimos 30 días (50 como mucho) --


async def _churn(username: str, n: int) -> None:
    """`n` altas y revocaciones seguidas (el ataque de F5), directo en el núcleo."""
    async with AsyncSession(get_engine(), expire_on_commit=False) as db:
        user = await db.scalar(select(User).where(User.username == username))
        assert user is not None
        for _ in range(n):
            created = await tokens.create(db, user, name="t", scope="read", days=7)
            await tokens.revoke(db, created.token, actor=username, reason="user")
        await db.commit()


async def test_list_is_bounded_and_keeps_active(make_user: MakeClient) -> None:
    c = await make_user("ana")
    await _churn("ana", 60)
    active = [
        (await c.post("/api/me/agent-tokens", json=BODY | {"name": f"a{i}"})).json()["id"]
        for i in range(10)
    ]
    items = (await c.get("/api/me/agent-tokens")).json()["items"]
    assert {t["id"] for t in items if t["status"] == "active"} == set(active)
    assert sum(t["status"] != "active" for t in items) == tokens.HISTORY_MAX == 50
    stamps = [t["created_at"] for t in items]
    assert stamps == sorted(stamps, reverse=True)
    # el tope de 10 sigue siendo solo de activos
    r = await c.post("/api/me/agent-tokens", json=BODY)
    assert (r.status_code, r.json()["detail"]) == (409, "too_many_tokens")


async def test_old_revoked_and_expired_tokens_drop_off_the_list(make_user: MakeClient) -> None:
    c = await make_user("ana")
    await _churn("ana", 2)
    long_ago = datetime.now(UTC) - timedelta(days=tokens.HISTORY_DAYS + 1)
    async with AsyncSession(get_engine()) as db:
        ids = (await db.scalars(select(AgentToken.id).order_by(AgentToken.created_at))).all()
        await db.execute(  # uno revocado hace más de 30 días
            update(AgentToken).where(AgentToken.id == ids[0]).values(revoked_at=long_ago)
        )
        await db.execute(  # otro, sin revocar pero caducado hace más de 30 días
            update(AgentToken)
            .where(AgentToken.id == ids[1])
            .values(
                revoked_at=None,
                revoked_reason=None,
                expires_at=long_ago,
                created_at=long_ago - timedelta(days=7),
            )
        )
        await db.commit()
    assert (await c.get("/api/me/agent-tokens")).json()["items"] == []
    recent = (await c.post("/api/me/agent-tokens", json=BODY)).json()["id"]
    await c.delete(f"/api/me/agent-tokens/{recent}")
    [tok] = (await c.get("/api/me/agent-tokens")).json()["items"]
    assert (tok["id"], tok["status"]) == (recent, "revoked")
