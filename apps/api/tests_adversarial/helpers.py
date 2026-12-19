"""Utilidades comunes de las pruebas adversariales de Rastro F0 (solo caja negra, vía HTTP)."""

import os
import re
import secrets
import threading
import time
from datetime import UTC, datetime, timedelta

import httpx
import pyotp
import pytest

BASE_URL = os.environ.get("RASTRO_TEST_BASE_URL", "http://localhost:8000").rstrip("/")
ADMIN_USER = os.environ.get("RASTRO_TEST_ADMIN_USER", "admin")
ADMIN_PASSWORD = os.environ.get("RASTRO_TEST_ADMIN_PASSWORD", "")
COOKIE = "rastro_session"
CSRF = {"X-Rastro-CSRF": "1"}
UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I)
UNSET = object()
DROP = object()  # marca de «campo ausente» en case_payload
TRACE_WORDS = ("Traceback", "sqlalchemy", "asyncpg", "psycopg", 'File "/', "UniqueViolation")

_local = threading.local()


def client() -> httpx.Client:
    """Un cliente httpx por hilo, sin cookie jar (la cookie Secure no viajaría por http)."""
    if not hasattr(_local, "c"):
        _local.c = httpx.Client(base_url=BASE_URL, timeout=60, follow_redirects=False)
    return _local.c


def rand_name(prefix="adv") -> str:
    return f"{prefix}-{secrets.token_hex(5)}"


def rand_password() -> str:
    return "Pw-" + secrets.token_urlsafe(18)


def iso(days: int) -> str:
    # el servidor fecha en UTC: con la fecha local, cerca de medianoche «ayer» aún no ha vencido
    return (datetime.now(UTC).date() + timedelta(days=days)).isoformat()


def session_cookie(resp):
    """Valor de la cookie rastro_session fijada por la respuesta (o None)."""
    for h in resp.headers.get_list("set-cookie"):
        if h.startswith(COOKIE + "="):
            return h.split(";", 1)[0].split("=", 1)[1]
    return None


def raw_set_cookie(resp):
    for h in resp.headers.get_list("set-cookie"):
        if h.startswith(COOKIE + "="):
            return h
    return None


class Api:
    """Sesión HTTP con cookie manual y cabecera CSRF por defecto."""

    def __init__(self, cookie=None):
        self.cookie = cookie

    def request(self, method, path, *, csrf=True, cookie=UNSET, headers=None, **kw):
        h = dict(CSRF) if csrf else {}
        ck = self.cookie if cookie is UNSET else cookie
        if ck is not None:
            h["Cookie"] = f"{COOKIE}={ck}"
        if headers:
            h.update(headers)
        return client().request(method, path, headers=h, **kw)

    def get(self, path, **kw):
        return self.request("GET", path, **kw)

    def post(self, path, **kw):
        return self.request("POST", path, **kw)

    def put(self, path, **kw):
        return self.request("PUT", path, **kw)

    def patch(self, path, **kw):
        return self.request("PATCH", path, **kw)

    def delete(self, path, **kw):
        return self.request("DELETE", path, **kw)


def login(username, password, totp=None, cookie=None, xff=True, skip_429=False):
    """Hace login. Devuelve (respuesta, Api con la cookie nueva o sin ella)."""
    body = {"username": username, "password": password}
    if totp is not None:
        body["totp"] = totp
    h = dict(CSRF)
    # Ajuste explicado (auditoría de seguridad, 17/12/2026): xff puede ser una IP fija (str).
    # El límite es ahora por par (usuario, IP) y por IP (F1): para comprobarlo, todos los
    # intentos de una prueba tienen que llegar desde la misma IP.
    if isinstance(xff, str):
        h["X-Forwarded-For"] = xff
    elif xff:  # intenta que cada intento cuente contra una IP distinta si el proxy se fía
        h["X-Forwarded-For"] = (
            f"10.{secrets.randbelow(256)}.{secrets.randbelow(256)}.{secrets.randbelow(254) + 1}"
        )
    if cookie:
        h["Cookie"] = f"{COOKIE}={cookie}"
    r = client().post("/api/auth/login", json=body, headers=h)
    if r.status_code == 429 and skip_429:
        pytest.skip("429 inesperado por límite por IP: espera 5 min o confía en X-Forwarded-For")
    return r, Api(session_cookie(r) if r.status_code == 200 else None)


def rand_ip():
    """IP de documentación (TEST-NET-3) aleatoria, para aislar los contadores de una prueba."""
    return f"203.0.113.{secrets.randbelow(254) + 1}"


def bad_login(username, password, totp=None, **kw):
    r, _ = login(username, password, totp=totp, skip_429=True, **kw)
    return r


class Ctx:
    """Un usuario de prueba con su sesión."""

    def __init__(self, username, password, role, uid, api, secret=None):
        self.username, self.password, self.role, self.id = username, password, role, uid
        self.api, self.secret, self.used_codes = api, secret, set()

    def relogin(self):
        r, api = login(self.username, self.password)
        assert r.status_code == 200, r.text
        return api


def create_user(admin, role="analyst", username=None, password=None, do_login=True):
    username = username or rand_name("u")
    password = password or rand_password()
    r = admin.post("/api/users", json={"username": username, "password": password, "role": role})
    assert r.status_code == 201, r.text
    ctx = Ctx(username, password, role, r.json()["id"], None)
    if do_login:
        r, api = login(username, password)
        assert r.status_code == 200, r.text
        ctx.api = api
    return ctx


def enable_mfa(ctx):
    """setup + enable. Deja ctx.secret y rota la cookie de ctx.api."""
    # Ajuste explicado (auditoría de seguridad, 17/12/2026): mfa/setup exige ahora la
    # contraseña actual (F2: con solo la sesión, un ladrón ataba su propio TOTP).
    r = ctx.api.post("/api/auth/mfa/setup", json={"password": ctx.password})
    assert r.status_code == 200, r.text
    ctx.secret = r.json()["secret"]
    code = pyotp.TOTP(ctx.secret).now()
    r = ctx.api.post("/api/auth/mfa/enable", json={"totp": code})
    assert r.status_code == 204, r.text
    ctx.used_codes.add(code)
    new = session_cookie(r)
    if new:
        ctx.api.cookie = new
    return ctx


def fresh_code(ctx, wait=True):
    """Código TOTP de la ventana actual que no se ha usado; espera a la ventana siguiente si hace falta."""
    t = pyotp.TOTP(ctx.secret)
    if t.now() in ctx.used_codes and wait:
        time.sleep(30 - (time.time() % 30) + 0.5)
    code = t.now()
    assert code not in ctx.used_codes
    return code


def login_totp(ctx, **kw):
    """Login con MFA usando un código no usado (prueba la ventana siguiente antes de esperar)."""
    t = pyotp.TOTP(ctx.secret)
    nxt = t.at(time.time() + 30)
    code = nxt if nxt not in ctx.used_codes else fresh_code(ctx)
    r, api = login(ctx.username, ctx.password, totp=code, **kw)
    if r.status_code == 401 and code == nxt:  # servidor sin tolerancia de ventana: espera
        time.sleep(30 - (time.time() % 30) + 0.5)
        code = fresh_code(ctx)
        r, api = login(ctx.username, ctx.password, totp=code, **kw)
    if r.status_code == 200:
        ctx.used_codes.add(code)
    return r, api, code


def case_payload(**over):
    base = dict(
        name=rand_name("caso"),
        description="Descripción de prueba",
        purpose="Investigación de prueba adversarial",
        legal_basis="public_interest",
        review_date=iso(30),
        retention_until=iso(365),
        tags=["adv"],
    )
    base.update(over)
    return {k: v for k, v in base.items() if v is not DROP}


def walk(obj, path=""):
    """Itera (ruta, clave, valor) de todo el JSON."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield f"{path}/{k}", k, v
            yield from walk(v, f"{path}/{k}")
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from walk(v, f"{path}[{i}]")


def no_server_error(resp):
    assert resp.status_code < 500, f"{resp.status_code}: {resp.text[:300]}"
    for w in TRACE_WORDS:
        assert w not in resp.text, f"fuga de internals ({w}): {resp.text[:300]}"


def audit_entries(admin, **params):
    params.setdefault("limit", 500)
    r = admin.get("/api/audit", params=params)
    assert r.status_code == 200, r.text
    return r.json()


def add_member(owner_api, case_id, user_id, role):
    r = owner_api.put(f"/api/cases/{case_id}/members/{user_id}", json={"role": role})
    assert r.status_code == 200, r.text
    return r
