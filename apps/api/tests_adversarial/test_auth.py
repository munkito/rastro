"""Autenticación y sesiones (F0-04, F0-06, RNF-01)."""

import statistics
import time

import pytest
from helpers import (
    Api,
    bad_login,
    login,
    no_server_error,
    rand_name,
    rand_password,
    raw_set_cookie,
    session_cookie,
)


def test_unknown_user_and_wrong_password_are_identical(make_user):
    """F0-04: usuario inexistente y contraseña incorrecta dan la misma respuesta (401 invalid_credentials)."""
    u = make_user()
    r1 = bad_login(u.username, "contraseña-incorrecta-123")
    r2 = bad_login(rand_name("nadie"), "contraseña-incorrecta-123")
    assert r1.status_code == r2.status_code == 401
    assert r1.json() == r2.json() == {"detail": "invalid_credentials"}
    assert session_cookie(r1) is None and session_cookie(r2) is None
    assert r1.headers.get("content-type") == r2.headers.get("content-type")


def test_unknown_user_and_wrong_password_similar_timing(make_user):
    """F0-04: el tiempo de respuesta no delata si el usuario existe (se debe verificar un hash ficticio)."""
    u = make_user()
    known, unknown = [], []
    for _ in range(3):
        t = time.perf_counter()
        bad_login(u.username, "mala-contraseña-1")
        known.append(time.perf_counter() - t)
        t = time.perf_counter()
        bad_login(rand_name("nadie"), "mala-contraseña-1")
        unknown.append(time.perf_counter() - t)
    a, b = statistics.median(known), statistics.median(unknown)
    assert abs(a - b) <= max(0.05, 0.6 * max(a, b)), f"known={a:.3f}s unknown={b:.3f}s"


def test_empty_password_rejected(make_user):
    """F0-04: contraseña vacía nunca autentica y no provoca 500."""
    u = make_user()
    r = bad_login(u.username, "")
    assert r.status_code in (401, 422)
    no_server_error(r)


def test_huge_password_1mb(make_user):
    """RNF-01: contraseña de 1 MB: respuesta controlada (401/413/422), sin 500 ni bloqueo largo."""
    u = make_user()
    t = time.perf_counter()
    r = bad_login(u.username, "A" * 1_000_000)
    assert r.status_code in (401, 413, 422), r.status_code
    assert time.perf_counter() - t < 20


def test_huge_username_1mb():
    """RNF-01: usuario de 1 MB no rompe el servidor."""
    r = bad_login("a" * 1_000_000, "x" * 12)
    assert r.status_code in (401, 413, 422)


@pytest.mark.parametrize(
    "username",
    [
        "ñandú-ünïcode",
        "日本語ユーザー",
        "👩‍💻",
        "adm\u0000in",
        "admin' OR '1'='1",
        "admin'--",
        "'; DROP TABLE users;--",
        "' OR 1=1 --",
        "admin\r\nSet-Cookie: x=y",
        "%00",
        "../../etc/passwd",
    ],
)
def test_weird_usernames_never_authenticate(username):
    """RNF-01: unicode, bytes nulos e inyección SQL en el usuario: 401/422, jamás 200 ni 500."""
    r = bad_login(username, "cualquier-contraseña-larga")
    assert r.status_code in (401, 422), (r.status_code, r.text)
    no_server_error(r)


@pytest.mark.parametrize("suffix", ["\u0000", "\n", " ", "\t", "​"])
def test_username_with_trailing_junk_does_not_match(make_user, suffix):
    """F0-04: `usuario+basura` con la contraseña correcta no autentica como `usuario` (truncado/normalización)."""
    u = make_user()
    r = bad_login(u.username + suffix, u.password)
    assert r.status_code in (401, 422), (suffix, r.status_code)
    no_server_error(r)


@pytest.mark.parametrize(
    "pw", ["' OR '1'='1", '" OR ""="', "x' --", "\u0000", "a\u0000" + "b" * 20]
)
def test_weird_passwords_never_authenticate(make_user, pw):
    """RNF-01: inyección SQL y bytes nulos en la contraseña: nunca 200 ni 500."""
    u = make_user()
    r = bad_login(u.username, pw)
    assert r.status_code in (401, 422)
    no_server_error(r)


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"username": "x"},
        {"password": "x" * 12},
        {"username": None, "password": None},
        {"username": ["a"], "password": {"x": 1}},
        {"username": 123, "password": 456},
        {"username": "a", "password": "b" * 12, "totp": {"a": 1}},
        [],
        "texto",
        None,
    ],
)
def test_login_malformed_bodies(body):
    """RNF-01: cuerpos mal formados o de tipo equivocado dan 4xx controlado."""
    from helpers import CSRF, client

    r = client().post("/api/auth/login", json=body, headers=CSRF)
    assert 400 <= r.status_code < 500, r.status_code
    no_server_error(r)


def test_login_broken_json_and_wrong_content_type():
    """RNF-01: JSON roto o content-type incorrecto no da 500."""
    from helpers import CSRF, client

    for kw in (
        {"content": b'{"username": ', "headers": {**CSRF, "content-type": "application/json"}},
        {
            "content": b"username=a&password=b",
            "headers": {**CSRF, "content-type": "application/x-www-form-urlencoded"},
        },
        {"content": b"\xff\xfe\x00", "headers": {**CSRF, "content-type": "application/json"}},
    ):
        r = client().post("/api/auth/login", **kw)
        assert 400 <= r.status_code < 500
        no_server_error(r)


def test_login_success_returns_user_and_cookie_flags(make_user):
    """F0-06 / spec cookies: HttpOnly, Secure, SameSite=Strict y Path=/ (aunque se hable por http directo)."""
    u = make_user(do_login=False)
    r, api = login(u.username, u.password)
    assert r.status_code == 200
    assert r.json()["username"] == u.username and r.json()["role"] == "analyst"
    c = raw_set_cookie(r)
    assert c, "no hay Set-Cookie rastro_session"
    low = c.lower()
    assert "httponly" in low and "secure" in low
    assert "samesite=strict" in low
    assert "path=/" in low
    assert api.cookie and len(api.cookie) >= 20


def test_me_without_cookie_and_with_garbage():
    """F0-06: /me sin cookie, con cookie basura, vacía o enorme: 401 not_authenticated, sin 500."""
    r = Api().get("/api/auth/me")
    assert r.status_code == 401 and r.json() == {"detail": "not_authenticated"}
    for junk in (
        "basura",
        "",
        "a" * 8000,
        "../../x",
        "00000000-0000-0000-0000-000000000000",
        "' OR 1=1--",
    ):
        r = Api().get("/api/auth/me", cookie=junk)
        assert r.status_code == 401, (junk[:20], r.status_code)
        no_server_error(r)
    r = Api().get("/api/auth/me", headers={"Cookie": "otra_cookie=valor"})
    assert r.status_code == 401


def test_cookie_value_is_not_guessable(make_user):
    """F0-06: dos logins seguidos dan ids de sesión distintos, largos y sin patrón evidente."""
    u = make_user()
    c1 = u.api.cookie
    c2 = u.relogin().cookie
    assert c1 != c2 and len(c1) >= 20 and len(set(c1)) > 8
    assert u.username not in c1


def test_session_fixation_old_cookie_does_not_survive_login(make_user):
    """F0-06: login con una cookie previa válida: el id cambia y la previa deja de valer."""
    u = make_user()
    old = u.api.cookie
    r, new = login(u.username, u.password, cookie=old)
    assert r.status_code == 200
    assert new.cookie and new.cookie != old
    assert new.get("/api/auth/me").status_code == 200
    assert Api(old).get("/api/auth/me").status_code == 401


def test_session_fixation_attacker_chosen_cookie():
    """F0-06: una cookie elegida por el atacante antes del login no se adopta como sesión."""
    for forged in ("atacante-fijo-0123456789", "A" * 64):
        u_r, _ = login("no-existe-" + rand_name(), rand_password(), cookie=forged, skip_429=True)
        assert session_cookie(u_r) != forged
        assert Api(forged).get("/api/auth/me").status_code == 401


def test_session_fixation_forged_cookie_with_real_login(make_user):
    """F0-06: login legítimo enviando una cookie forjada: la cookie devuelta es otra y la forjada sigue sin valer."""
    u = make_user()
    forged = "forjada-" + rand_name()
    r, api = login(u.username, u.password, cookie=forged)
    assert r.status_code == 200 and api.cookie != forged
    assert Api(forged).get("/api/auth/me").status_code == 401


def test_logout_invalidates_server_side(make_user):
    """F0-06: tras logout, reusar la cookie da 401 (no basta con borrarla en el cliente)."""
    u = make_user()
    cookie = u.api.cookie
    assert u.api.post("/api/auth/logout").status_code == 204
    r = Api(cookie).get("/api/auth/me")
    assert r.status_code == 401
    assert Api(cookie).get("/api/cases").status_code == 401
    assert Api(cookie).post("/api/cases", json={}).status_code == 401  # ni siquiera llega a validar


def test_logout_does_not_kill_other_sessions(make_user):
    """F0-06: el logout solo invalida la sesión usada; otra sesión del mismo usuario sigue viva."""
    u = make_user()
    other = u.relogin()
    assert u.api.post("/api/auth/logout").status_code == 204
    assert other.get("/api/auth/me").status_code == 200


def test_logout_twice_or_anonymous_is_controlled(make_user):
    """F0-06: logout repetido o anónimo no da 500."""
    u = make_user()
    cookie = u.api.cookie
    u.api.post("/api/auth/logout")
    r = Api(cookie).post("/api/auth/logout")
    assert r.status_code in (204, 401)
    r = Api().post("/api/auth/logout")
    assert r.status_code in (204, 401)


def test_old_session_cookie_replayed_after_new_login_logout(make_user):
    """F0-06: logout + login nuevo: la cookie antigua sigue muerta (el id no se reutiliza)."""
    u = make_user()
    old = u.api.cookie
    u.api.post("/api/auth/logout")
    new = u.relogin()
    assert new.cookie != old
    assert Api(old).get("/api/auth/me").status_code == 401


@pytest.mark.parametrize(
    "method,path,body",
    [
        ("POST", "/api/cases", "caso"),
        ("POST", "/api/auth/logout", None),
        ("POST", "/api/auth/mfa/setup", None),
        ("POST", "/api/auth/password", "pw"),
        ("POST", "/api/users", "user"),
        ("PATCH", "/api/users/{me}", {"locale": "en"}),
        ("PATCH", "/api/cases/{case}", {"name": "csrf"}),
        ("DELETE", "/api/cases/{case}?confirm=x", None),
        ("PUT", "/api/cases/{case}/members/{me}", {"role": "viewer"}),
        ("POST", "/api/cases/{case}/graphs", {"name": "csrf"}),
        ("PATCH", "/api/graphs/{graph}", {"name": "csrf"}),
        ("DELETE", "/api/graphs/{graph}", None),
    ],
)
def test_state_change_without_csrf_header_is_403(
    admin, admin_me, make_case, analyst, method, path, body
):
    """RNF-01: toda petición que cambia estado sin X-Rastro-CSRF recibe 403 csrf, aunque la cookie sea válida."""
    case = make_case(analyst)
    graph = analyst.api.get(f"/api/cases/{case['id']}/graphs").json()[0]["id"]
    if body == "caso":
        from helpers import case_payload

        body = case_payload()
    elif body == "user":
        body = {"username": rand_name("csrf"), "password": rand_password(), "role": "viewer"}
    elif body == "pw":
        body = {"current_password": analyst.password, "new_password": rand_password()}
    path = path.format(me=analyst.id, case=case["id"], graph=graph)
    api = analyst.api if "/users" not in path or method == "PATCH" else admin
    kw = {"json": body} if body is not None else {}
    r = api.request(method, path, csrf=False, **kw)
    assert r.status_code == 403, (method, path, r.status_code, r.text)
    if r.status_code == 403 and "users" not in path:
        assert r.json().get("detail") == "csrf"
    # el estado no cambió: el caso sigue existiendo con su nombre
    assert analyst.api.get(f"/api/cases/{case['id']}").json()["name"] == case["name"]


def test_csrf_header_wrong_value_is_rejected(analyst):
    """RNF-01: la cabecera con valor vacío o «0» no vale (hallazgo menor si solo se comprueba su presencia)."""
    from helpers import case_payload

    for val in ("0", ""):
        r = analyst.api.post(
            "/api/cases", json=case_payload(), csrf=False, headers={"X-Rastro-CSRF": val}
        )
        assert r.status_code == 403, (val, r.status_code)
