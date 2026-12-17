"""Fugas de información en las respuestas (F0-04, F0-12, RNF-01, RNF-09)."""

import re

import pytest
from helpers import CSRF, Api, bad_login, client, no_server_error, rand_name, rand_password, walk

FORBIDDEN_KEY = re.compile(
    r"password|passwd|hash|mfa_secret|totp_secret|secret|salt|api_key|token|private", re.I
)
# Ajuste explicado: el contrato incluye ahora `disabled` (lo necesita la pantalla de usuarios).
USER_KEYS = {"id", "username", "role", "mfa_enabled", "locale", "disabled", "created_at"}


def scan(resp, label, allow=()):
    if "json" not in resp.headers.get("content-type", ""):
        return
    data = resp.json()
    for path, key, val in walk(data):
        assert key in allow or not FORBIDDEN_KEY.search(key), f"{label}: clave sensible {path}"
        if isinstance(val, str):
            assert "$argon2" not in val and "argon2id" not in val.lower(), (
                f"{label}: hash en {path}"
            )


def test_user_objects_have_exactly_the_contract_fields(admin, make_user, analyst):
    """F0-04: `User` solo tiene los campos del contrato; nunca hashes ni secretos."""
    u = make_user()
    r, _ = __import__("helpers").login(u.username, u.password)
    shapes = [
        r.json(),
        u.api.get("/api/auth/me").json(),
        admin.patch(f"/api/users/{u.id}", json={"role": "viewer"}).json(),
    ]
    # Ajuste explicado: el contrato solo admite `role` y `disabled` en PATCH; `locale` da 422.
    created = admin.post(
        "/api/users",
        json={"username": rand_name("u"), "password": rand_password(), "role": "viewer"},
    )
    assert created.status_code == 201
    shapes.append(created.json())
    shapes += admin.get("/api/users").json()
    for s in shapes:
        assert set(s) == USER_KEYS, set(s) ^ USER_KEYS


def test_no_sensitive_keys_anywhere_in_main_endpoints(
    admin, analyst, auditor, make_case, make_user
):
    """RNF-01: ninguna respuesta de la API incluye password_hash, mfa_secret ni claves parecidas."""
    c = make_case(analyst)
    cid = c["id"]
    gid = analyst.api.get(f"/api/cases/{cid}/graphs").json()[0]["id"]
    for label, r in {
        "me": analyst.api.get("/api/auth/me"),
        "users": admin.get("/api/users"),
        "cases": analyst.api.get("/api/cases"),
        "case": analyst.api.get(f"/api/cases/{cid}"),
        "members": analyst.api.get(f"/api/cases/{cid}/members"),
        "graphs": analyst.api.get(f"/api/cases/{cid}/graphs"),
        "patch_case": analyst.api.patch(f"/api/cases/{cid}", json={"description": "d"}),
        "patch_graph": analyst.api.patch(f"/api/graphs/{gid}", json={"name": "g"}),
        "audit": admin.get("/api/audit", params={"limit": 500}),
        "audit_auditor": auditor.api.get("/api/audit"),
        "health": Api().get("/api/health"),
    }.items():
        assert r.status_code == 200, (label, r.status_code)
        scan(r, label)


def test_mfa_setup_only_returns_secret_to_the_owner_and_not_after(make_user):
    """RNF-01: el secreto solo sale en mfa/setup; /me y login no lo repiten."""
    u = make_user()
    # Ajuste explicado (auditoría de seguridad, 17/12/2026): mfa/setup pide la contraseña (F2).
    s = u.api.post("/api/auth/mfa/setup", json={"password": u.password}).json()["secret"]
    r, _ = __import__("helpers").login(u.username, u.password)
    assert s not in r.text and s not in u.api.get("/api/auth/me").text
    assert s not in Api().get("/api/health").text


def test_validation_errors_do_not_echo_passwords(admin, make_user):
    """RNF-01: los 422 de FastAPI incluyen `input`; no pueden devolver contraseñas en claro."""
    pw = "Eco-" + rand_name("pw") + "-corta"
    u = make_user()
    cases = [
        client().post("/api/auth/login", json={"password": pw}, headers=CSRF),
        client().post("/api/auth/login", json={"username": 5, "password": pw}, headers=CSRF),
        admin.post("/api/users", json={"username": "AA", "password": pw, "role": "viewer"}),
        admin.post(
            "/api/users", json={"username": rand_name("u"), "password": pw[:8], "role": "viewer"}
        ),
        admin.post("/api/users", json={"username": rand_name("u"), "password": pw, "role": "nope"}),
        u.api.post(
            "/api/auth/password", json={"current_password": u.password, "new_password": pw[:6]}
        ),
        u.api.post("/api/auth/password", json={"current_password": pw, "new_password": 5}),
        u.api.post("/api/auth/password", json={"current_password": u.password}),
    ]
    for r in cases:
        assert r.status_code in (400, 401, 422)
        for secret in (pw, pw[:8], pw[:6], u.password):
            assert secret not in r.text, f"eco de contraseña en {r.request.url}: {r.text[:200]}"


def test_totp_not_echoed_in_validation_errors(mfa_user):
    """RNF-01: un `totp` mal formado no se refleja entero en el 422 junto con credenciales."""
    r = bad_login(mfa_user.username, mfa_user.password, totp={"x": mfa_user.password})
    assert mfa_user.password not in r.text


@pytest.mark.parametrize(
    "method,path",
    [
        ("GET", "/api/cases/%00"),
        ("GET", "/api/cases/..%2f..%2fetc%2fpasswd"),
        ("GET", "/api/cases/" + "a" * 20000),
        ("GET", "/api/nope"),
        ("GET", "/api/cases/%ff"),
        ("POST", "/api/auth/mfa/enable"),
        ("GET", "/api/audit?limit=%00"),
        ("GET", "/api/users?x=" + "%27" * 500),
        ("TRACE", "/api/cases"),
        ("OPTIONS", "/api/cases"),
        ("HEAD", "/api/health"),
        ("GET", "//api/cases"),
        ("GET", "/api/cases/"),
        ("GET", "/api/health/../cases"),
    ],
)
def test_error_pages_do_not_leak_internals(analyst, method, path):
    """RNF-01: rutas y parámetros raros dan 4xx/2xx limpios, sin trazas, SQL ni rutas de ficheros."""
    r = analyst.api.request(method, path)
    assert r.status_code < 500, (method, path[:40], r.status_code)
    no_server_error(r)
    low = r.text.lower()
    assert (
        "select " not in low
        and "/usr/" not in low
        and "/app/" not in low
        and "site-packages" not in low
    )


def test_error_responses_hide_server_versions(analyst):
    """RNF-01: las respuestas de error no anuncian versiones de framework/servidor de forma excesiva."""
    r = analyst.api.get("/api/cases/no-existe")
    server = r.headers.get("server", "").lower()
    assert "python" not in server and not re.search(r"\d+\.\d+\.\d+", server), server
    assert "x-powered-by" not in r.headers


def test_unauthenticated_error_does_not_reveal_resource_existence(analyst, make_case):
    """F0-07: sin sesión, un caso real y uno inexistente reciben exactamente la misma respuesta."""
    c = make_case(analyst)
    import uuid

    a = Api().get(f"/api/cases/{c['id']}")
    b = Api().get(f"/api/cases/{uuid.uuid4()}")
    assert a.status_code == b.status_code == 401 and a.json() == b.json()


def test_health_is_public_and_minimal():
    """F0-02/RNF-01: /api/health sin autenticación, sin datos internos más allá de status/db/redis."""
    r = Api().get("/api/health")
    assert r.status_code == 200 and r.json() == {"status": "ok", "db": "ok", "redis": "ok"}


def test_metrics_do_not_contain_credentials(admin, make_user):
    """F0-12: si /metrics responde, no contiene contraseñas, cookies de sesión ni hashes."""
    u = make_user()
    r = Api().get("/metrics")
    if r.status_code != 200:
        pytest.skip(f"/metrics no se sirve en este puerto ({r.status_code})")
    for secret in (u.password, u.api.cookie, "$argon2"):
        assert secret not in r.text
    assert "# HELP" in r.text or "# TYPE" in r.text


def test_login_response_does_not_leak_through_headers(make_user):
    """RNF-01: el login no devuelve la cookie ni secretos en cabeceras distintas de Set-Cookie ni en el cuerpo."""
    u = make_user(do_login=False)
    r, api = __import__("helpers").login(u.username, u.password)
    assert api.cookie not in r.text
    for k, v in r.headers.items():
        if k.lower() != "set-cookie":
            assert api.cookie not in v and u.password not in v
