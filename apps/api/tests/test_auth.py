"""Login, sesiones, MFA y contraseñas (F0-04 a F0-06)."""

import pyotp

from tests.conftest import ADMIN, PASSWORD, Client, MakeClient, login, new_client


async def test_login_wrong_password_same_as_missing_user(anon: Client) -> None:
    """F0-04: no se revela si el usuario existe."""
    a = await anon.post("/api/auth/login", json={"username": "root", "password": "x" * 12})
    b = await anon.post("/api/auth/login", json={"username": "nadie", "password": "x" * 12})
    assert a.status_code == b.status_code == 401
    assert a.json() == b.json() == {"detail": "invalid_credentials"}


async def test_cookie_flags_and_me(anon: Client) -> None:
    r = await anon.post("/api/auth/login", json={"username": ADMIN[0], "password": ADMIN[1]})
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "secure" in cookie and "samesite=strict" in cookie
    me = await anon.get("/api/auth/me")
    assert me.json()["username"] == "root"
    assert "password_hash" not in me.text and "mfa_secret" not in me.text


async def test_session_rotates_and_logout_invalidates() -> None:
    """F0-06."""
    a = await login(*ADMIN)
    old = a.cookies["rastro_session"]
    r = await a.post("/api/auth/login", json={"username": ADMIN[0], "password": ADMIN[1]})
    new = r.cookies["rastro_session"]
    assert new != old
    stale = new_client()
    stale.cookies.set("rastro_session", old)
    assert (await stale.get("/api/auth/me")).status_code == 401
    assert (await a.post("/api/auth/logout")).status_code == 204
    replay = new_client()
    replay.cookies.set("rastro_session", new)
    assert (await replay.get("/api/auth/me")).status_code == 401


async def test_csrf_header_required(anon: Client) -> None:
    r = await anon.post(
        "/api/auth/login", json={"username": "root", "password": "x"}, headers={"X-Rastro-CSRF": ""}
    )
    assert r.status_code == 403 and r.json() == {"detail": "csrf"}


async def test_rate_limit(anon: Client) -> None:
    for _ in range(10):
        await anon.post("/api/auth/login", json={"username": "root", "password": "x" * 12})
    r = await anon.post("/api/auth/login", json={"username": ADMIN[0], "password": ADMIN[1]})
    assert r.status_code == 429


async def test_mfa_flow_and_no_reuse(make_user: MakeClient) -> None:
    """F0-05."""
    c = await make_user("ana")
    secret = (await c.post("/api/auth/mfa/setup", json={"password": PASSWORD})).json()["secret"]
    assert (await c.post("/api/auth/mfa/enable", json={"totp": "000000"})).status_code == 400
    code = pyotp.TOTP(secret).now()
    assert (await c.post("/api/auth/mfa/enable", json={"totp": code})).status_code == 204
    assert (await c.get("/api/auth/me")).json()["mfa_enabled"] is True

    fresh = new_client()
    body = {"username": "ana", "password": PASSWORD}
    assert (await fresh.post("/api/auth/login", json=body)).json() == {"detail": "mfa_required"}
    bad = await fresh.post("/api/auth/login", json={**body, "totp": "123456"})
    assert bad.json()["detail"] == "invalid_totp"
    # El código usado para activar ya no vale: no se reutiliza.
    again = await fresh.post("/api/auth/login", json={**body, "totp": code})
    assert again.json()["detail"] == "invalid_totp"


async def test_password_change_kills_other_sessions(make_user: MakeClient) -> None:
    a = await make_user("bea")
    b = await login("bea")
    r = await a.post(
        "/api/auth/password",
        json={"current_password": PASSWORD, "new_password": "nueva-clave-larga-2"},
    )
    assert r.status_code == 204
    assert (await a.get("/api/auth/me")).status_code == 200
    assert (await b.get("/api/auth/me")).status_code == 401
    weak = await a.post(
        "/api/auth/password", json={"current_password": "nueva-clave-larga-2", "new_password": "x"}
    )
    assert weak.status_code == 422


async def test_disabled_user_cannot_login(admin: Client, make_user: MakeClient) -> None:
    c = await make_user("caro")
    uid = (await c.get("/api/auth/me")).json()["id"]
    assert (await admin.patch(f"/api/users/{uid}", json={"disabled": True})).status_code == 200
    assert (await c.get("/api/auth/me")).status_code == 401
    r = await new_client().post("/api/auth/login", json={"username": "caro", "password": PASSWORD})
    assert r.status_code == 401
