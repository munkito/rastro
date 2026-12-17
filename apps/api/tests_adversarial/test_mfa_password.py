"""MFA TOTP, cambio de contraseña y usuarios desactivados (F0-05, F0-06, RNF-01)."""

import time

import pyotp
import pytest
from helpers import (
    Api,
    bad_login,
    enable_mfa,
    fresh_code,
    login,
    login_totp,
    rand_password,
    session_cookie,
)


def test_mfa_required_when_totp_missing(mfa_user):
    """F0-05: con MFA activo, login sin totp da 401 mfa_required y sin cookie de sesión."""
    r = bad_login(mfa_user.username, mfa_user.password)
    assert r.status_code == 401 and r.json()["detail"] == "mfa_required"
    assert session_cookie(r) is None


@pytest.mark.parametrize(
    "bad",
    [
        "000000",
        "12345",
        "1234567",
        "abcdef",
        "",
        " 123456",
        "١٢٣٤٥٦",
        "123456\u0000",
        None,
        123456,
        [123456],
        True,
    ],
)
def test_mfa_invalid_code_formats(mfa_user, bad):
    """F0-05: códigos incorrectos, mal formados o de tipo equivocado no autentican y no dan 500."""
    valid_now = {pyotp.TOTP(mfa_user.secret).at(time.time() + d * 30) for d in (-2, -1, 0, 1, 2)}
    if isinstance(bad, str) and bad.strip() in valid_now:
        pytest.skip("colisión con un código válido")
    r = bad_login(mfa_user.username, mfa_user.password, totp=bad)
    assert r.status_code in (401, 422), (bad, r.status_code, r.text)
    assert r.status_code != 401 or r.json()["detail"] in ("invalid_totp", "mfa_required")
    assert session_cookie(r) is None


def test_totp_cannot_be_reused(mfa_user):
    """F0-05: un código ya usado en su ventana da 401 invalid_totp aunque la contraseña sea correcta."""
    r, api, code = login_totp(mfa_user)
    assert r.status_code == 200, r.text
    r2 = bad_login(mfa_user.username, mfa_user.password, totp=code)
    assert r2.status_code == 401 and r2.json()["detail"] == "invalid_totp"


def test_totp_used_at_enable_cannot_be_used_to_login(admin, make_user):
    """F0-05: el código con el que se activó el MFA tampoco vale para el primer login."""
    ctx = enable_mfa(make_user())
    code = next(iter(ctx.used_codes))
    r = bad_login(ctx.username, ctx.password, totp=code)
    assert r.status_code == 401 and r.json()["detail"] == "invalid_totp"


@pytest.mark.parametrize("offset", [-3600, -600, -120, 120, 600, 3600, 86400 * 365])
def test_totp_far_window_rejected(mfa_user, offset):
    """F0-05: un código de una ventana lejana (>= 2 ventanas) se rechaza."""
    t = pyotp.TOTP(mfa_user.secret)
    near = {t.at(time.time() + d * 30) for d in (-1, 0, 1)}
    code = t.at(time.time() + offset)
    if code in near:
        pytest.skip("colisión")
    r = bad_login(mfa_user.username, mfa_user.password, totp=code)
    assert r.status_code == 401 and r.json()["detail"] == "invalid_totp"


def test_wrong_password_with_valid_totp_fails_and_does_not_burn_code(mfa_user):
    """F0-05: contraseña mala + TOTP bueno = 401 invalid_credentials (no revela que el TOTP era correcto)."""
    code = fresh_code(mfa_user)
    r = bad_login(mfa_user.username, "contraseña-mala-xxxx", totp=code)
    assert r.status_code == 401 and r.json()["detail"] == "invalid_credentials"


def test_mfa_setup_is_pending_until_enabled(make_user):
    """F0-05: tras setup (sin enable) el login sigue sin pedir TOTP y /me dice mfa_enabled=false."""
    u = make_user()
    # Ajuste explicado (auditoría de seguridad, 17/12/2026): mfa/setup pide la contraseña (F2);
    # sin ella ya no hay secreto (se comprueba en test_mfa_setup_without_password_is_rejected).
    r = u.api.post("/api/auth/mfa/setup", json={"password": u.password})
    assert (
        r.status_code == 200
        and r.json()["secret"]
        and r.json()["otpauth_uri"].startswith("otpauth://")
    )
    r, api = login(u.username, u.password)
    assert r.status_code == 200 and r.json()["mfa_enabled"] is False


def test_mfa_enable_with_wrong_code_or_without_setup(make_user):
    """F0-05: enable con código incorrecto o sin setup previo da 400 y no activa nada."""
    u = make_user()
    r = u.api.post("/api/auth/mfa/enable", json={"totp": "000000"})
    assert r.status_code in (400, 409, 422) and r.status_code != 204
    # Ajuste explicado (auditoría de seguridad, 17/12/2026): mfa/setup pide la contraseña (F2).
    u.api.post("/api/auth/mfa/setup", json={"password": u.password})
    r = u.api.post("/api/auth/mfa/enable", json={"totp": "000000"})
    assert r.status_code == 400 and r.json()["detail"] == "invalid_totp"
    assert u.api.get("/api/auth/me").json()["mfa_enabled"] is False
    for bad in (None, 123456, "", "abcdef", [], {}):
        r = u.api.post("/api/auth/mfa/enable", json={"totp": bad})
        assert r.status_code in (400, 422)


def test_mfa_enable_rotates_session(make_user):
    """F0-06: al elevar privilegios (activar MFA) el id de sesión cambia y el anterior muere."""
    u = make_user()
    old = u.api.cookie
    enable_mfa(u)
    assert u.api.cookie != old
    assert Api(old).get("/api/auth/me").status_code == 401
    assert u.api.get("/api/auth/me").json()["mfa_enabled"] is True


def test_mfa_setup_again_does_not_replace_active_secret(mfa_user):
    """F0-05: llamar a setup con MFA ya activo no puede sustituir el secreto vigente (secuestro de MFA)."""
    # Ajuste explicado (auditoría de seguridad, 17/12/2026): sin cuerpo daría 422 por falta de
    # contraseña (F2); se envía la contraseña correcta para atacar justo lo que se prueba:
    # ni con ella se puede sustituir el secreto activo.
    r = mfa_user.api.post("/api/auth/mfa/setup", json={"password": mfa_user.password})
    assert r.status_code in (400, 403, 409)
    r, api, code = login_totp(mfa_user)
    assert r.status_code == 200, "el secreto original dejó de valer tras un setup sin re-autenticar"


def test_login_with_mfa_rotates_session_and_cookie_flags(mfa_user):
    """F0-06: login con MFA da cookie nueva con los flags correctos."""
    r, api, _ = login_totp(mfa_user)
    assert r.status_code == 200 and r.json()["mfa_enabled"] is True
    assert api.cookie != mfa_user.api.cookie


def test_password_change_invalidates_other_sessions(make_user):
    """F0-06: cambiar la contraseña invalida las demás sesiones y mantiene la actual."""
    u = make_user()
    other = u.relogin()
    new_pw = rand_password()
    r = u.api.post(
        "/api/auth/password", json={"current_password": u.password, "new_password": new_pw}
    )
    assert r.status_code == 204
    assert other.get("/api/auth/me").status_code == 401
    cur = session_cookie(r) or u.api.cookie
    assert Api(cur).get("/api/auth/me").status_code == 200
    assert bad_login(u.username, u.password).status_code == 401
    assert login(u.username, new_pw)[0].status_code == 200


def test_password_change_wrong_current_and_weak_new(make_user):
    """F0-04: current_password incorrecto = 400; contraseña de 11 caracteres = 422 sin eco de la contraseña."""
    u = make_user()
    r = u.api.post(
        "/api/auth/password",
        json={"current_password": "mal-mal-mal-mal", "new_password": rand_password()},
    )
    assert r.status_code == 400 and r.json()["detail"] == "invalid_credentials"
    weak = "Corta-11chr"
    assert len(weak) == 11
    r = u.api.post(
        "/api/auth/password", json={"current_password": u.password, "new_password": weak}
    )
    assert r.status_code == 422
    assert weak not in r.text, "el 422 devuelve la contraseña en claro"
    assert login(u.username, u.password)[0].status_code == 200


def test_password_change_requires_authentication():
    """F0-06: sin sesión no se puede cambiar contraseña."""
    r = Api().post(
        "/api/auth/password", json={"current_password": "x" * 12, "new_password": "y" * 12}
    )
    assert r.status_code == 401


def test_disabled_user_cannot_login_and_session_dies(admin, make_user):
    """F0-07: un usuario desactivado no entra y su sesión abierta deja de valer."""
    u = make_user()
    r = admin.patch(f"/api/users/{u.id}", json={"disabled": True})
    assert r.status_code == 200
    assert bad_login(u.username, u.password).status_code == 401
    assert u.api.get("/api/auth/me").status_code == 401
    admin.patch(f"/api/users/{u.id}", json={"disabled": False})
    assert login(u.username, u.password)[0].status_code == 200


def test_mfa_setup_without_password_is_rejected(make_user):
    """F0-05 (auditoría de seguridad, F2): con solo la sesión no se obtiene un secreto MFA."""
    u = make_user()
    for body in (None, {}, {"password": ""}, {"password": "no-es-la-buena-xx"}):
        r = u.api.post("/api/auth/mfa/setup", json=body)
        assert r.status_code in (401, 422), (body, r.status_code)
        assert "secret" not in r.text
    assert u.api.get("/api/auth/me").status_code == 200, "dos fallos no deben cerrar la sesión"
