"""F21: la activación de MFA limita y audita los fallos de TOTP como el login."""

import time

import pyotp

from rastro_api.core.auth import ratelimit
from tests.conftest import PASSWORD, AuditReader, Client, MakeClient


async def _pending(make_user: MakeClient) -> tuple[Client, str]:
    c = await make_user("mia")
    setup = await c.post("/api/auth/mfa/setup", json={"password": PASSWORD})
    return c, str(setup.json()["secret"])


async def test_enable_failures_are_limited_and_audited(
    make_user: MakeClient, audit_log: AuditReader
) -> None:
    c, secret = await _pending(make_user)
    for _ in range(ratelimit.TOTP_MAX_FAILURES):
        r = await c.post("/api/auth/mfa/enable", json={"totp": "000000"})
        assert r.status_code == 400
    good = pyotp.TOTP(secret).at(time.time() + 30)
    r = await c.post("/api/auth/mfa/enable", json={"totp": good})
    assert r.status_code == 429, "el código bueno activó MFA durante el bloqueo"
    es = await audit_log(action="auth.mfa_enable_failed")
    assert len(es) == ratelimit.TOTP_MAX_FAILURES and es[0]["actor"] == "mia"
    assert len(await audit_log(action="auth.mfa_failed")) == 1
    assert len(await audit_log(action="auth.mfa_enabled")) == 0


async def test_enable_success_resets_counter(make_user: MakeClient) -> None:
    c, secret = await _pending(make_user)
    for _ in range(ratelimit.TOTP_MAX_FAILURES - 1):
        assert (await c.post("/api/auth/mfa/enable", json={"totp": "000000"})).status_code == 400
    r = await c.post("/api/auth/mfa/enable", json={"totp": pyotp.TOTP(secret).now()})
    assert r.status_code == 204
