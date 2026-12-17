"""Seguridad de F0 tras la auditoría (17/12/2026): límites de login, reautenticación, TOTP y auditoría.

Caja negra: salen de docs/api/F0.md (Límites), REQUIREMENTS F0-04/05/06 y SYSTEM_DESIGN 2.1.
Necesitan que la API confíe en X-Forwarded-For (RASTRO_TRUST_PROXY=true): con RASTRO_TEST_TRUST_PROXY=0
se saltan las que dependen de simular IPs distintas.
Las pruebas de sesiones, paginación y cuotas están en test_security_f0_quotas.py.
"""

import os
import secrets
import time
from concurrent.futures import ThreadPoolExecutor

import pyotp
import pytest
from helpers import audit_entries, enable_mfa, login, rand_name, rand_password

needs_proxy = pytest.mark.skipif(
    os.environ.get("RASTRO_TEST_TRUST_PROXY") == "0", reason="la API no confía en X-Forwarded-For"
)


def uip() -> str:
    """IPv4 aleatoria del rango 100.64/10 (no colisiona con las otras pruebas)."""
    return f"100.{64 + secrets.randbelow(64)}.{secrets.randbelow(256)}.{1 + secrets.randbelow(254)}"


def wrong_code(secret: str) -> str:
    t = pyotp.TOTP(secret)
    ok = {t.at(time.time() + d) for d in (-60, -30, 0, 30, 60)}
    while True:
        c = f"{secrets.randbelow(10**6):06d}"
        if c not in ok:
            return c


def audit_for(admin, actor, action):
    return audit_entries(admin, actor=actor, action=action)


# ---------- Límite de login por (usuario, IP) y por IP (F0-04) ----------


@needs_proxy
def test_attacker_ip_cannot_lock_owner_out(make_user):
    """F0-04: 15 fallos desde la IP A no impiden entrar al dueño desde la IP B (ni con el nombre en mayúsculas)."""
    u = make_user(do_login=False)
    a, b = uip(), uip()
    codes = [login(u.username, f"mala-{i}-xxxxxxxx", xff=a)[0].status_code for i in range(15)]
    assert 429 in codes, "el atacante nunca fue limitado"
    assert login(u.username, u.password, xff=a)[0].status_code == 429
    r, _ = login(u.username, u.password, xff=b)
    assert r.status_code == 200, f"el dueño quedó bloqueado desde otra IP: {r.status_code}"


@needs_proxy
def test_per_ip_limit_applies_across_usernames(make_user):
    """F0-04: 10 fallos de una IP con usuarios distintos bloquean la IP entera (incluido un usuario válido)."""
    u = make_user(do_login=False)
    ip, other = uip(), uip()
    seen = []
    for i in range(14):
        seen.append(login(rand_name("ghost"), "mala-contraseña-1", xff=ip)[0].status_code)
    first = seen.index(429) + 1 if 429 in seen else None
    assert first is not None and 10 <= first <= 12, f"429 en el intento {first}: {seen}"
    assert login(u.username, u.password, xff=ip)[0].status_code == 429
    assert login(u.username, u.password, xff=other)[0].status_code == 200


@needs_proxy
def test_nine_failures_then_correct_login_still_enters(make_user):
    """F0-04: con 9 fallos (por debajo del límite) la contraseña correcta entra, y puede repetirse."""
    # No se comprueba el «poner a cero» con más fallos después: el contador por IP, que no se
    # reinicia, se confundiría con el del par (ambigüedad de la documentación, no un defecto).
    u = make_user(do_login=False)
    ip = uip()
    for i in range(9):
        assert login(u.username, f"mala-{i}-xxxxxxxx", xff=ip)[0].status_code == 401
    assert login(u.username, u.password, xff=ip)[0].status_code == 200
    assert login(u.username, u.password, xff=ip)[0].status_code == 200


@needs_proxy
def test_burst_of_30_parallel_attempts_does_not_exceed_limit(make_user):
    """F0-04: una ráfaga de 30 intentos simultáneos desde una IP evalúa como mucho 10 (se cuenta antes del hash)."""
    u = make_user(do_login=False)
    ip = uip()

    def hit(i):
        return login(u.username, f"rafaga-{i}-xxxxxxxx", xff=ip)[0].status_code

    with ThreadPoolExecutor(30) as ex:
        codes = list(ex.map(hit, range(30)))
    evaluated = codes.count(401)
    assert set(codes) <= {401, 429}, codes
    assert evaluated <= 10, f"{evaluated} intentos evaluados de 30 (límite 10): {codes}"
    assert codes.count(429) >= 20


@needs_proxy
def test_burst_with_correct_password_cannot_slip_past_limit(make_user):
    """F0-04: 10 fallos previos + 20 intentos paralelos con la contraseña correcta desde esa IP: ninguno entra."""
    u = make_user(do_login=False)
    ip = uip()
    for i in range(10):
        login(u.username, f"mala-{i}-xxxxxxxx", xff=ip)
    with ThreadPoolExecutor(20) as ex:
        codes = list(
            ex.map(lambda _: login(u.username, u.password, xff=ip)[0].status_code, range(20))
        )
    assert codes == [429] * 20, codes


@needs_proxy
def test_ipv6_same_slash64_shares_counter(make_user):
    """F0-04: las IPv6 cuentan por /64: 12 fallos desde direcciones distintas del mismo /64 bloquean todo el /64."""
    u = make_user(do_login=False)
    net = f"2001:db8:{secrets.randbelow(0xFFFF):x}:{secrets.randbelow(0xFFFF):x}"
    codes = [
        login(rand_name("g"), "mala-contraseña-1", xff=f"{net}::{i + 1:x}")[0].status_code
        for i in range(13)
    ]
    assert 429 in codes, f"el /64 no se agrupó: {codes}"
    r, _ = login(u.username, u.password, xff=f"{net}:ffff:ffff:ffff:ffff")
    assert r.status_code == 429, "otra dirección del mismo /64 no está limitada"
    other = f"2001:db8:{secrets.randbelow(0xFFFF):x}:ffff::1"
    assert login(u.username, u.password, xff=other)[0].status_code == 200, (
        "otro /64 quedó bloqueado"
    )


@needs_proxy
def test_xff_last_hop_is_the_one_counted(make_user):
    """SYSTEM_DESIGN: se toma el último salto de X-Forwarded-For: cambiar el primero no reinicia el contador."""
    u = make_user(do_login=False)
    last, other = uip(), uip()
    codes = [
        login(rand_name("g"), "mala-contraseña-1", xff=f"{uip()}, {last}")[0].status_code
        for _ in range(13)
    ]
    assert 429 in codes, f"un atacante evita el límite falsificando el primer salto: {codes}"
    assert login(u.username, u.password, xff=other)[0].status_code == 200


# ---------- mfa/setup y reautenticación (F0-05, F3) ----------


def test_mfa_setup_without_or_wrong_password_gives_no_secret(make_user):
    """F0-05: mfa/setup sin contraseña, vacía, nula o incorrecta nunca devuelve el secreto."""
    u = make_user()
    cases = [
        ({}, (400, 422)),
        ({"password": None}, (400, 401, 422)),
        ({"password": ""}, (400, 401, 422)),
        ({"password": 12345}, (400, 401, 422)),
        ({"password": "incorrecta-1234"}, (401,)),
        ({"password": u.password.upper()}, (401,)),
        ({"password": [u.password]}, (400, 422)),
    ]
    for body, allowed in cases:
        r = u.api.post("/api/auth/mfa/setup", json=body)
        assert r.status_code in allowed, (body, r.status_code, r.text)
        assert "secret" not in r.text and "otpauth" not in r.text, r.text
    assert (
        u.api.get("/api/auth/me").status_code == 200
    )  # menos de 5 fallos de contraseña: sesión viva
    assert u.api.get("/api/auth/me").json()["mfa_enabled"] is False


def test_mfa_setup_five_wrong_passwords_close_session_then_429(make_user):
    """F0-05/F3: al 5.º fallo de contraseña en mfa/setup se cierra la sesión; después, 429 aun con la correcta."""
    u = make_user()
    codes = [
        u.api.post("/api/auth/mfa/setup", json={"password": f"mala-{i}-xxxxxxxx"}).status_code
        for i in range(5)
    ]
    assert codes[:4] == [401] * 4, codes
    assert codes[4] in (401, 429), codes
    assert u.api.get("/api/auth/me").status_code == 401, "la sesión sigue viva tras 5 fallos"
    r, api2 = login(u.username, u.password)
    assert r.status_code == 200, "el login no está limitado por la reautenticación"
    r = api2.post("/api/auth/mfa/setup", json={"password": u.password})
    assert r.status_code == 429 and "secret" not in r.text, f"{r.status_code} {r.text}"


def test_reauth_failures_are_audited(admin, make_user):
    """F0-05/F3: cada fallo de reautenticación se audita como auth.reauth_failed con el actor correcto."""
    u = make_user()
    before = len(audit_for(admin, u.username, "auth.reauth_failed"))
    for i in range(3):
        u.api.post("/api/auth/mfa/setup", json={"password": f"mala-{i}-xxxxxxxx"})
    assert len(audit_for(admin, u.username, "auth.reauth_failed")) - before == 3


def test_password_change_five_wrong_closes_session_then_429(make_user):
    """F3: 5 fallos de current_password: 400 x4, sesión cerrada y después 429 aun con la contraseña correcta."""
    u = make_user()
    new = rand_password()
    codes = [
        u.api.post(
            "/api/auth/password",
            json={"current_password": f"mala-{i}-xxxxxxxx", "new_password": new},
        ).status_code
        for i in range(5)
    ]
    assert codes[:4] == [400] * 4, codes
    assert codes[4] in (400, 429), codes
    assert u.api.get("/api/auth/me").status_code == 401
    r, api2 = login(u.username, u.password)
    assert r.status_code == 200, "la contraseña no debe haber cambiado"
    r = api2.post("/api/auth/password", json={"current_password": u.password, "new_password": new})
    assert r.status_code == 429, (
        f"se pudo cambiar la contraseña durante el bloqueo: {r.status_code}"
    )
    assert login(u.username, new)[0].status_code == 401


def test_reauth_limit_is_shared_between_setup_and_password(make_user):
    """F3: «comparten un límite por usuario»: 3 fallos en mfa/setup + 2 en password cierran la sesión."""
    u = make_user()
    for i in range(3):
        u.api.post("/api/auth/mfa/setup", json={"password": f"mala-{i}-xxxxxxxx"})
    for i in range(2):
        u.api.post(
            "/api/auth/password",
            json={"current_password": f"mala-{i}-xxxxxxxx", "new_password": rand_password()},
        )
    assert u.api.get("/api/auth/me").status_code == 401, "los límites no se comparten"


def test_reauth_lock_does_not_spill_to_other_users(make_user):
    """F3: el límite es por usuario: bloquear a uno no afecta a la reautenticación de otro."""
    a, b = make_user(), make_user()
    for i in range(6):
        a.api.post("/api/auth/mfa/setup", json={"password": f"mala-{i}-xxxxxxxx"})
    r = b.api.post("/api/auth/mfa/setup", json={"password": b.password})
    assert r.status_code == 200, r.text


# ---------- Paso TOTP del login (F0-05, F10) ----------


def test_totp_failures_lock_totp_step_and_stop_guessing(mfa_user):
    """F0-05: 5 códigos incorrectos bloquean el paso TOTP 15 min; luego ni el código correcto entra (429)."""
    u = mfa_user
    codes = []
    for _ in range(8):  # IPs distintas: el bloqueo es por usuario, no por IP
        r, _ = login(u.username, u.password, totp=wrong_code(u.secret), xff=uip())
        codes.append(r.status_code)
    assert 429 in codes, f"nunca se bloqueó el paso TOTP: {codes}"
    first = codes.index(429) + 1
    assert 5 <= first <= 7, f"bloqueo en el intento {first}: {codes}"
    assert 200 not in codes
    good = pyotp.TOTP(u.secret).at(time.time() + 30)
    for ip in (uip(), uip()):
        r, _ = login(u.username, u.password, totp=good, xff=ip)
        assert r.status_code == 429, f"el código correcto pasó durante el bloqueo: {r.status_code}"


def test_totp_lock_is_audited_and_scoped_to_user(admin, mfa_user, make_user):
    """F0-05: se audita auth.mfa_failed, y otro usuario con MFA no queda bloqueado."""
    u, v = mfa_user, enable_mfa(make_user())
    for _ in range(7):
        login(u.username, u.password, totp=wrong_code(u.secret), xff=uip())
    assert audit_for(admin, u.username, "auth.mfa_failed"), "sin auditoría auth.mfa_failed"
    r, _ = login(v.username, v.password, totp=pyotp.TOTP(v.secret).at(time.time() + 30), xff=uip())
    assert r.status_code == 200, f"otro usuario quedó bloqueado: {r.status_code} {r.text}"


def test_totp_parallel_guessing_is_capped(mfa_user):
    """F10: 40 intentos TOTP erróneos en paralelo desde IPs distintas: solo unos pocos se evalúan (≤5, margen 1)."""
    u = mfa_user

    def hit(_):
        return login(u.username, u.password, totp=wrong_code(u.secret), xff=uip())[0].status_code

    with ThreadPoolExecutor(40) as ex:
        codes = list(ex.map(hit, range(40)))
    assert codes.count(401) <= 6, f"{codes.count(401)} códigos evaluados: {codes}"


def test_mfa_required_not_counted_as_failure_and_is_audited(admin, mfa_user):
    """F7: login sin totp devuelve mfa_required, no cuenta como fallo y se audita con la IP."""
    u = mfa_user
    ip = uip()
    for _ in range(12):
        r, _ = login(u.username, u.password, xff=ip)
        assert r.status_code == 401 and r.json()["detail"] == "mfa_required", r.text
    entries = audit_for(admin, u.username, "auth.login_mfa_required")
    assert len(entries) >= 12
    assert any(ip in str(e) for e in entries), "la auditoría no recoge la IP"
    assert "password" not in str(entries).lower().replace("auth.", "")


# ---------- Auditoría (F8) ----------


def test_unknown_username_not_stored_in_audit(admin):
    """F8: login fallido con usuario inexistente: actor `unknown`, el texto recibido no se guarda en ninguna parte."""
    secret_text = "NoGuardar" + secrets.token_hex(6)
    before = len(audit_for(admin, "unknown", "auth.login_failed"))
    r, _ = login(secret_text, "mala-contraseña-1", xff=uip())
    assert r.status_code == 401
    after = audit_for(admin, "unknown", "auth.login_failed")
    assert len(after) == before + 1, "no se registró el intento como actor unknown"
    everything = audit_entries(admin, limit=500)
    assert secret_text not in str(everything) and secret_text.lower() not in str(everything).lower()
    assert not audit_entries(admin, actor=secret_text)


def test_wrong_password_with_known_user_keeps_real_actor(admin, make_user):
    """F8: con un usuario real, el actor sigue siendo su nombre (la anonimización es solo para inexistentes)."""
    u = make_user(do_login=False)
    login(u.username, "mala-contraseña-1", xff=uip())
    assert audit_for(admin, u.username, "auth.login_failed")
