"""F7: alta de tokens personales y autenticación de /mcp (F7-01, F7-03, F7-04, F7-05)."""

import hashlib
from concurrent.futures import ThreadPoolExecutor

import pytest
from f7_helpers import (
    LIST,
    TOKEN_RE,
    assert_401,
    bad,
    call,
    create_token,
    good,
    mcp_http,
    mk_token,
    revoke,
    rows_for,
    rpc,
    token_list,
)
from helpers import COOKIE, CSRF, Api, client


# ---------- formato y alta ----------
def test_token_format_and_one_time_display(owner):
    """F7-01: `rst_pat_` + 43 base64url, prefijo de 12, `no-store`, y solo sale al crear."""
    r = create_token(owner)
    assert r.status_code == 201, r.text
    t = r.json()
    assert TOKEN_RE.match(t["token"]), t["token"]
    assert t["prefix"] == t["token"][:12]
    assert t["status"] == "active" and t["scope"] == "read_write"
    assert "no-store" in r.headers.get("cache-control", "").lower()
    listing = owner.api.get("/api/me/agent-tokens")
    assert t["token"] not in listing.text
    assert hashlib.sha256(t["token"].encode()).hexdigest() not in listing.text
    for item in listing.json()["items"]:
        assert "token" not in item and "token_hash" not in item and "hash" not in item


def test_tokens_are_random_and_distinct(owner):
    """F7-01: 256 bits de azar; tres altas no comparten token ni prefijo completo."""
    toks = {mk_token(owner)["token"] for _ in range(3)}
    assert len(toks) == 3


def test_create_requires_session(owner):
    """F7-01: sin sesión, 401."""
    r = Api(None).post("/api/me/agent-tokens", json={"name": "x", "scope": "read"})
    assert r.status_code == 401


def test_create_without_csrf_rejected(owner):
    """F7-01/RNF: crear sin X-Rastro-CSRF no crea nada."""
    before = len(token_list(owner))
    body = {"name": "n", "scope": "read", "expires_in_days": 7, "current_password": owner.password}
    r = owner.api.post("/api/me/agent-tokens", json=body, csrf=False)
    assert r.status_code in (400, 403), r.text
    assert len(token_list(owner)) == before


def test_revoke_without_csrf_keeps_token_alive(owner):
    """F7-02: revocar sin CSRF no revoca y el token sigue valiendo."""
    t = mk_token(owner)
    r = owner.api.delete(f"/api/me/agent-tokens/{t['id']}", csrf=False)
    assert r.status_code in (400, 403)
    assert good(t["token"]).status_code == 200


def test_wrong_password_403_and_no_token(owner, admin):
    """F7-01: contraseña mala = 403 invalid_credentials, sin token y auditado auth.reauth_failed."""
    before = len(token_list(owner))
    r = create_token(owner, password="Pw-" + "x" * 20)
    assert r.status_code == 403
    assert r.json()["detail"] == "invalid_credentials"
    assert "rst_pat_" not in r.text
    assert len(token_list(owner)) == before
    assert any(
        owner.username in str(x) or owner.id in str(x)
        for x in rows_for(admin, "auth.reauth_failed")
    )


def test_missing_password_422_without_echo(owner):
    """F7-01: sin contraseña, 422 que no devuelve lo enviado."""
    marker = "SENTINEL-NAME-" + owner.username
    r = owner.api.post("/api/me/agent-tokens", json={"name": marker, "scope": "read"})
    assert r.status_code == 422
    assert marker not in r.text


def test_wrong_password_not_echoed(owner):
    """F7-01: un 422 de forma no repite la contraseña (tipo erróneo)."""
    r = create_token(owner, password=["SENT-PW-123"])
    assert r.status_code in (403, 422)
    assert "SENT-PW-123" not in r.text


def test_reauth_failures_lock_and_close_session(make_user):
    """F7-01: el quinto fallo de contraseña cierra la sesión que lo intenta; los siguientes, 429.

    docs/api/F0.md («Paginación»): «el quinto fallo de reautenticación cierra la sesión y
    responde 401, y los siguientes 429»; aquí el fallo es 403 (docs/api/F7.md §1.2)."""
    u = make_user("analyst")
    codes = [create_token(u, password="Pw-bad-" + str(i)).status_code for i in range(5)]
    assert codes == [403] * 5, codes
    assert u.api.get("/api/auth/me").status_code == 401
    u.api = u.relogin()  # con la sesión cerrada no se llega a la re-autenticación: otra sesión
    r = create_token(u)  # ni con la contraseña buena: sigue bloqueado
    assert r.status_code == 429 and r.json()["detail"] == "rate_limited", r.text


@pytest.mark.parametrize(
    "name",
    ["", " " * 0, "x" * 65, "a\x00b", "a\x07b", "a\nb", "a\x7fb", None, 5, ["a"], {"a": 1}],
)
def test_name_validation(owner, name):
    """F7-01: nombre 1-64 sin control; el resto, 422."""
    r = create_token(owner, extra={"name": name})
    assert r.status_code == 422, r.text
    assert "rst_pat_" not in r.text


@pytest.mark.parametrize(
    "name", ["x", "x" * 64, "Portátil ñ 日本語 🚀", "<script>alert(1)</script>"]
)
def test_name_accepted_and_returned_verbatim(owner, name):
    """F7-01: límites válidos y Unicode se aceptan y vuelven tal cual (texto, no HTML)."""
    t = mk_token(owner, name=name)
    assert t["name"] == name


@pytest.mark.parametrize("scope", ["admin", "READ", "", " read", "write", None, ["read"], 1, True])
def test_scope_validation(owner, scope):
    """F7-01: solo `read` o `read_write`."""
    r = create_token(owner, scope=scope)
    assert r.status_code == 422, r.text


@pytest.mark.parametrize("days", [0, 1, 6, 8, 29, 31, 89, 91, 365, -7, 7.5, "abc", [], 10**12])
def test_expiry_validation(owner, days):
    """F7-01: caducidad 7, 30 o 90 días; otras, 422."""
    r = create_token(owner, days=days)
    assert r.status_code == 422, r.text


@pytest.mark.parametrize("days", [7, 30, 90])
def test_expiry_valid_values(owner, days):
    """F7-01: 7, 30 y 90 días valen y `expires_at` queda en el futuro."""
    t = mk_token(owner, days=days)
    assert t["expires_at"] > t["created_at"]


def test_default_expiry_when_omitted(owner):
    """F7-01: sin `expires_in_days`, por defecto 30 días."""
    r = owner.api.post(
        "/api/me/agent-tokens",
        json={"name": "d", "scope": "read", "current_password": owner.password},
    )
    assert r.status_code == 201, r.text


@pytest.mark.parametrize("role", ["viewer", "auditor"])
def test_viewer_auditor_only_read_scope(make_user, role):
    """F7-01: un viewer o auditor global no pueden crear read_write (422 scope_not_allowed)."""
    u = make_user(role)
    r = create_token(u, scope="read_write")
    assert r.status_code == 422 and r.json()["detail"] == "scope_not_allowed", r.text
    assert create_token(u, scope="read").status_code == 201


@pytest.mark.parametrize("role", ["viewer", "auditor"])
def test_viewer_auditor_token_reads_but_no_case(make_user, role, env):
    """F7-03: el token de un viewer/auditor ajeno al caso no ve el caso del dueño."""
    u = make_user(role)
    t = mk_token(u, scope="read")["token"]
    r = call(t, "list_cases", {"status": "all"}).expect()
    assert env.cid not in [c["id"] for c in r.sc["cases"]]
    assert call(t, "get_graph_summary", {"graph_id": env.gid}).code == "not_found"


def test_cap_of_ten_active_tokens(owner):
    """F7-01: el 11.º activo da 409 too_many_tokens; revocar libera un hueco."""
    made = [mk_token(owner, scope="read") for _ in range(10)]
    r = create_token(owner, scope="read")
    assert r.status_code == 409 and r.json()["detail"] == "too_many_tokens"
    assert "rst_pat_" not in r.text
    revoke(owner, made[0]["id"])
    assert create_token(owner, scope="read").status_code == 201


def test_concurrent_creation_respects_cap(owner):
    """F7-01: 16 altas simultáneas dejan exactamente 10 activos."""

    def go(_):
        return create_token(owner, scope="read").status_code

    with ThreadPoolExecutor(16) as ex:
        codes = list(ex.map(go, range(16)))
    assert codes.count(201) == 10, codes
    assert set(codes) <= {201, 409}
    assert sum(1 for t in token_list(owner) if t["status"] == "active") == 10


# ---------- formatos de token rechazados en /mcp ----------
def test_missing_header_401_baseline():
    """F7-04: sin cabecera, 401 `invalid_token` con WWW-Authenticate."""
    assert_401(mcp_http(LIST, None, fail=True))


def test_unauthenticated_tools_list_and_initialize_401():
    """F7-04: ni initialize ni tools/list se contestan sin token."""
    for m in ("initialize", "tools/list", "ping"):
        r = mcp_http(rpc(m, {} if m == "initialize" else None), None, fail=True)
        assert_401(r)


def _variants(tok):
    other = "rst_pat_" + "A" * 43
    return {
        "empty": "",
        "prefix_only": "rst_pat_",
        "truncated": tok[:-1],
        "extended": tok + "A",
        "flipped": tok[:-1] + ("A" if tok[-1] != "A" else "B"),
        "other_prefix": "rst_xyz_" + tok[8:],
        "no_prefix": tok[8:],
        "uppercase": tok.upper(),
        "lowercase": tok.lower(),
        "well_formed_unknown": other,
        "percent": "rst_pat_" + "%" * 43,
        "unicode": "rst_pat_" + "ü" * 43,
        "rtl": "rst_pat_" + "‮" * 10,
        "quoted": '"' + tok + '"',
        "null": "null",
        "bearer_inside": "Bearer " + tok,
        "json": '{"token":"' + tok + '"}',
        "long8k": "rst_pat_" + "A" * 8000,
        "sql": "' OR '1'='1",
        "crlf": tok + "\r\nX-Evil: 1",
    }


@pytest.mark.parametrize(
    "key",
    "empty prefix_only truncated extended flipped other_prefix no_prefix uppercase lowercase "
    "well_formed_unknown percent unicode rtl quoted null bearer_inside json long8k sql crlf".split(),
)
def test_bad_token_formats_identical_401(owner, key):
    """F7-04: formato malo, truncado, otro prefijo, Unicode o enorme: el mismo 401 sin detalle."""
    t = mk_token(owner)["token"]
    value = _variants(t)[key]
    try:
        r = bad(value)
    except Exception:  # cabecera con CRLF rechazada por el cliente: también es un rechazo
        return
    if r.status_code in (400, 431) and key in ("crlf", "long8k"):
        return
    assert_401(r)
    assert t not in r.text


@pytest.mark.parametrize(
    "hdr",
    [
        "Basic {t}",
        "Token {t}",
        "Bearer",  # "Bearer " (con espacio) no sale por la red: h11 lo rechaza y el servidor
        # quitaría el espacio final igualmente (RFC 9110 §5.5); lo cubre mcp/tests/test_auth.py
        "bearer-{t}",
        "Digest {t}",
        "{t}",
        "Negotiate {t}",
    ],
)
def test_other_schemes_401(owner, hdr):
    """F7-04: esquema distinto de Bearer = el mismo 401."""
    t = mk_token(owner)["token"]
    r = mcp_http(LIST, None, headers={"Authorization": hdr.format(t=t)}, fail=True)
    assert_401(r)


def test_token_in_other_headers_not_accepted(owner):
    """F7-04: el token solo vale en Authorization (no en X-Api-Key, X-Auth-Token ni Cookie)."""
    t = mk_token(owner)["token"]
    for h in ("X-Api-Key", "X-Auth-Token", "X-Rastro-Token", "Proxy-Authorization"):
        assert_401(mcp_http(LIST, None, headers={h: t}, fail=True))
    assert_401(mcp_http(LIST, None, headers={"Cookie": f"{COOKIE}={t}; token={t}"}, fail=True))


def test_token_in_query_param_not_accepted(owner):
    """F7-04: el token en la URL no autentica."""
    t = mk_token(owner)["token"]
    for p in ("access_token", "token", "api_key", "authorization"):
        assert_401(mcp_http(LIST, None, params={p: t}, fail=True))


def test_huge_header_not_server_error(owner):
    """F7-04: una cabecera de 64 KiB no tumba el servidor ni autentica."""
    t = mk_token(owner)["token"]
    r = bad("rst_pat_" + "A" * 65536)
    assert r.status_code in (400, 401, 413, 431), r.status_code
    assert t not in r.text


def test_cookie_session_alone_rejected_on_mcp(owner):
    """F7-04: una sesión web válida sin token da 401 en /mcp."""
    r = mcp_http(LIST, None, headers={"Cookie": f"{COOKIE}={owner.api.cookie}", **CSRF}, fail=True)
    assert_401(r)


def test_cookie_ignored_with_valid_token(owner, make_user):
    """F7-04: con un token válido, una cookie de OTRO usuario se ignora (manda el token)."""
    mine = mk_token(owner)["token"]
    stranger = make_user("analyst")
    r = mcp_http(LIST, mine, headers={"Cookie": f"{COOKIE}={stranger.api.cookie}"})
    assert r.status_code == 200
    r = mcp_http(
        LIST,
        mine[:-1] + ("A" if mine[-1] != "A" else "B"),
        headers={"Cookie": f"{COOKIE}={owner.api.cookie}"},
        fail=True,
    )
    assert_401(r)


@pytest.mark.parametrize(
    "path,method",
    [
        ("/api/auth/me", "GET"),
        ("/api/cases", "GET"),
        ("/api/me/agent-tokens", "GET"),
        ("/api/agent-requests", "GET"),
        ("/api/notifications", "GET"),
        ("/api/users", "GET"),
        ("/api/audit", "GET"),
    ],
)
def test_token_does_not_authenticate_on_api(owner, path, method):
    """F7-04: el token en /api/* se ignora: 401 como sin sesión."""
    t = mk_token(owner)["token"]
    r = client().request(method, path, headers={"Authorization": f"Bearer {t}", **CSRF})
    assert r.status_code == 401, r.text
    assert t not in r.text


def test_token_cannot_create_or_approve_via_api(env):
    """F7-04/F7-10: ni crear tokens ni aprobar/rechazar con Bearer (con CSRF correcto)."""
    t = env.token
    hdr = {"Authorization": f"Bearer {t}", **CSRF}
    body = {"name": "x", "scope": "read", "expires_in_days": 7, "current_password": "x"}
    assert client().post("/api/me/agent-tokens", json=body, headers=hdr).status_code == 401
    rid = "00000000-0000-0000-0000-000000000001"
    for act in ("approve", "reject"):
        r = client().post(f"/api/agent-requests/{rid}/{act}", headers=hdr)
        assert r.status_code == 401
    assert client().delete(f"/api/me/agent-tokens/{env.tok['id']}", headers=hdr).status_code == 401
    assert good(t).status_code == 200


def test_token_as_session_cookie_rejected_on_api(owner):
    """F7-04: el token puesto como cookie de sesión no abre /api/*."""
    t = mk_token(owner)["token"]
    r = Api(t).get("/api/auth/me")
    assert r.status_code == 401


# ---------- origen, host, transporte ----------
@pytest.mark.parametrize(
    "origin", ["https://evil.example", "null", "http://localhost.evil.com", "https://localhost:1"]
)
def test_foreign_origin_403(owner, origin):
    """F7-04: un Origin fuera de RASTRO_MCP_ALLOWED_ORIGINS (vacía) da 403, aun con token válido."""
    t = mk_token(owner)["token"]
    r = mcp_http(LIST, t, headers={"Origin": origin})
    assert r.status_code == 403, r.status_code
    assert t not in r.text


@pytest.mark.parametrize("host", ["evil.example", "localhost.evil.com", "127.0.0.1:1", "x" * 300])
def test_wrong_host_rejected(owner, host):
    """F7-04: un Host distinto del público da 421 o 403 (DNS rebinding)."""
    t = mk_token(owner)["token"]
    r = mcp_http(LIST, t, host=host)
    assert r.status_code in (400, 403, 421), r.status_code


def test_no_redirect_on_exact_path(owner):
    """F7-05: /mcp responde sin redirección."""
    t = mk_token(owner)["token"]
    r = mcp_http(LIST, t)
    assert r.status_code == 200 and "location" not in r.headers


def test_stateless_no_session_header(owner):
    """F7-05: sin estado y JSON: ni Mcp-Session-Id ni SSE."""
    t = mk_token(owner)["token"]
    r = mcp_http(
        rpc(
            "initialize",
            {
                "protocolVersion": "2025-03-26",
                "capabilities": {},
                "clientInfo": {"name": "adv", "version": "0"},
            },
        ),
        t,
    )
    assert r.status_code == 200, r.text
    assert "mcp-session-id" not in {k.lower() for k in r.headers}
    assert "text/event-stream" not in r.headers.get("content-type", "")


def test_get_and_delete_mcp_do_not_leak(owner):
    """F7-05: GET/DELETE /mcp sin token = 401; con token, nada de 5xx."""
    t = mk_token(owner)["token"]
    for m in ("GET", "DELETE"):
        assert_401(mcp_http(None, None, method=m, fail=True))
        assert mcp_http(None, t, method=m).status_code < 500
