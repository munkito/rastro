"""Auditoría de seguridad de F0: límites de login, hash fuera del event loop y rastro en auditoría.

Hallazgos F1, F5, F7, F8 y F10 (docs/CHANGELOG.md, «Seguridad (auditoría de F0)»).
"""

import asyncio
import threading
import time
from collections import Counter

import pyotp
import pytest

from rastro_api.core.auth import passwords, ratelimit
from rastro_api.main import app
from rastro_api.settings import get_settings
from tests.conftest import ADMIN, PASSWORD, AuditReader, Client, MakeClient, new_client

WRONG = "contraseña-incorrecta-1"


@pytest.fixture
def trust_proxy(monkeypatch: pytest.MonkeyPatch) -> None:
    """Permite simular la IP del cliente con X-Forwarded-For."""
    monkeypatch.setattr(get_settings(), "trust_proxy", True)
    monkeypatch.setattr(get_settings(), "trusted_proxies_raw", "127.0.0.1/32")  # peer de ASGI


async def attempt(user: str, password: str, ip: str, **extra: str) -> int:
    async with new_client() as c:
        r = await c.post(
            "/api/auth/login",
            json={"username": user, "password": password, **extra},
            headers={"X-Forwarded-For": ip},
        )
        return r.status_code


# --- F1: bloqueo por (usuario, IP), por IP y atómico ------------------------------------------


@pytest.mark.parametrize(
    ("ip", "bucket"),
    [
        ("203.0.113.7", "203.0.113.7"),
        ("2001:db8:1:2:aaaa::1", "2001:db8:1:2::/64"),
        ("2001:db8:1:2:ffff:ffff:ffff:ffff", "2001:db8:1:2::/64"),
        ("::ffff:198.51.100.4", "198.51.100.4"),
        ("no-es-una-ip", "no-es-una-ip"),
    ],
)
def test_ip_bucket(ip: str, bucket: str) -> None:
    assert ratelimit.ip_bucket(ip) == bucket


async def test_attacker_cannot_lock_admin_from_another_ip(trust_proxy: None) -> None:
    for _ in range(12):
        assert await attempt(ADMIN[0], WRONG, "198.51.100.66") in (401, 429)
    # El atacante sigue bloqueado, incluso con la contraseña buena...
    assert await attempt(ADMIN[0], ADMIN[1], "198.51.100.66") == 429
    # ...pero el admin entra desde su propia IP.
    assert await attempt(ADMIN[0], ADMIN[1], "203.0.113.10") == 200


async def test_pair_limit_is_case_insensitive(trust_proxy: None) -> None:
    for _ in range(10):
        assert await attempt("ROOT", WRONG, "198.51.100.1") == 401
    assert await attempt("root", ADMIN[1], "198.51.100.1") == 429


async def test_ip_limit_with_rotating_usernames(trust_proxy: None) -> None:
    codes = [await attempt(f"spray-{i}", WRONG, "198.51.100.2") for i in range(11)]
    assert codes[:10] == [401] * 10 and codes[10] == 429


async def test_ipv6_is_grouped_by_64(trust_proxy: None) -> None:
    codes = [await attempt(f"v6-{i}", WRONG, f"2001:db8:5:6::{i + 1:x}") for i in range(11)]
    assert codes[10] == 429, "cada dirección del mismo /64 contó como un cliente distinto"
    assert await attempt("v6-otro", WRONG, "2001:db8:5:7::1") == 401  # otro /64


async def test_concurrent_burst_gets_exactly_the_limit(trust_proxy: None) -> None:
    """La comprobación es atómica: de 25 intentos simultáneos solo pasan 10 al hash."""
    codes = await asyncio.gather(*(attempt("root", WRONG, "198.51.100.3") for _ in range(25)))
    assert Counter(codes) == {401: 10, 429: 15}


async def test_success_resets_pair_and_releases_ip(trust_proxy: None) -> None:
    for _ in range(9):
        assert await attempt("root", WRONG, "198.51.100.4") == 401
    assert await attempt("root", ADMIN[1], "198.51.100.4") == 200
    # El par empieza de cero y la IP solo guarda los 9 fallos: el 10.º fallo aún es 401.
    assert await attempt("root", WRONG, "198.51.100.4") == 401
    assert await attempt("otro", WRONG, "198.51.100.4") == 429


async def test_successful_logins_do_not_fill_the_ip_counter(trust_proxy: None) -> None:
    for _ in range(12):
        assert await attempt("root", ADMIN[1], "198.51.100.5") == 200


# --- F5: Argon2 en hilos con concurrencia acotada ----------------------------------------------


async def test_hash_does_not_block_event_loop() -> None:
    ticks = 0

    async def ticker() -> None:
        nonlocal ticks
        while True:
            await asyncio.sleep(0.001)
            ticks += 1

    task = asyncio.create_task(ticker())
    await asyncio.gather(*(passwords.hash_password_async("una-clave-larga-1") for _ in range(4)))
    task.cancel()
    assert ticks >= 5, "el event loop se quedó bloqueado durante el hash"


async def test_hash_concurrency_is_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    lock, running, peak = threading.Lock(), [0], [0]

    def slow_hash(password: str) -> str:
        with lock:
            running[0] += 1
            peak[0] = max(peak[0], running[0])
        time.sleep(0.05)
        with lock:
            running[0] -= 1
        return "x"

    monkeypatch.setattr(passwords, "hash_password", slow_hash)
    await asyncio.gather(*(passwords.hash_password_async("p") for _ in range(12)))
    assert peak[0] <= passwords.HASH_CONCURRENCY == 4


async def test_verify_async_matches_sync() -> None:
    h = await passwords.hash_password_async("una-clave-larga-1")
    assert await passwords.verify_password_async(h, "una-clave-larga-1")
    assert not await passwords.verify_password_async(h, "otra-clave-larga")
    assert not await passwords.verify_password_async(None, "una-clave-larga-1")


# --- F7, F8 y F10: auditoría y límite propio del TOTP ------------------------------------------


async def _mfa_user(make_user: MakeClient) -> str:
    c = await make_user("mia")
    setup = await c.post("/api/auth/mfa/setup", json={"password": PASSWORD})
    secret: str = setup.json()["secret"]
    r = await c.post("/api/auth/mfa/enable", json={"totp": pyotp.TOTP(secret).now()})
    assert r.status_code == 204
    return secret


async def test_mfa_required_is_audited_with_ip(
    audit_log: AuditReader, make_user: MakeClient, trust_proxy: None
) -> None:
    await _mfa_user(make_user)
    async with new_client() as c:
        r = await c.post(
            "/api/auth/login",
            json={"username": "mia", "password": PASSWORD},
            headers={"X-Forwarded-For": "203.0.113.9"},
        )
    assert r.status_code == 401 and r.json() == {"detail": "mfa_required"}
    es = await audit_log(action="auth.login_mfa_required")
    assert [(e["actor"], e["details"]) for e in es] == [("mia", {"ip": "203.0.113.9"})]


async def test_unknown_username_is_not_stored_in_audit(
    audit_log: AuditReader, anon: Client
) -> None:
    typed = "MiContraseñaPorError-123"
    r = await anon.post("/api/auth/login", json={"username": typed, "password": WRONG})
    assert r.status_code == 401
    await anon.post("/api/auth/login", json={"username": "root", "password": WRONG})
    es = await audit_log(action="auth.login_failed")
    assert {e["actor"] for e in es} == {"unknown", "root"}
    assert typed not in str(await audit_log())


async def test_totp_failures_lock_the_totp_step(
    admin: Client, audit_log: AuditReader, make_user: MakeClient
) -> None:
    secret = await _mfa_user(make_user)
    body = {"username": "mia", "password": PASSWORD}
    async with new_client() as c:
        for _ in range(5):
            r = await c.post("/api/auth/login", json={**body, "totp": "000000"})
            assert r.json()["detail"] == "invalid_totp"
        good = pyotp.TOTP(secret).at(time.time() + 30)
        r = await c.post("/api/auth/login", json={**body, "totp": good})
        assert r.status_code == 429, "el código bueno entró durante el bloqueo de TOTP"
    uid = next(u["id"] for u in (await admin.get("/api/users")).json() if u["username"] == "mia")
    ttl = await app.state.redis.ttl(f"rl:totp:{uid}")
    assert 800 < ttl <= ratelimit.TOTP_LOCK_SECONDS
    es = await audit_log(action="auth.mfa_failed")
    assert len(es) == 1 and es[0]["actor"] == "mia"


async def test_totp_success_resets_its_counter(make_user: MakeClient) -> None:
    secret = await _mfa_user(make_user)
    body = {"username": "mia", "password": PASSWORD}
    async with new_client() as c:
        for _ in range(4):
            await c.post("/api/auth/login", json={**body, "totp": "000000"})
        good = pyotp.TOTP(secret).at(time.time() + 30)
        assert (await c.post("/api/auth/login", json={**body, "totp": good})).status_code == 200
        for _ in range(4):
            r = await c.post("/api/auth/login", json={**body, "totp": "000000"})
            assert r.json()["detail"] == "invalid_totp"
