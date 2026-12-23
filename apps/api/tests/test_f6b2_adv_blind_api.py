# ruff: noqa: RUF001, RUF005, SIM222, S104  (pruebas a ciegas: datos hostiles a propósito)
"""F6b-2 (ADR 0016), pruebas adversariales a ciegas: comprobar claves de fuentes (F6b2-05/06/07).

Escritas desde REQUIREMENTS §5c-octies, el ADR 0016 y F6b-2-PLAN (D3, D7), sin ver la
implementación. Sin red: respx, o un resolvedor/backend falsos cuando importa la IP real.
Las del aviso al activar paquetes (D2) están en `test_f6b2_adv_blind_terms.py`.
"""

import asyncio
import json
import logging
from collections.abc import Iterator
from typing import Any

import httpcore
import httpx
import pytest
import respx

from rastro_api.core.transforms import http as http_mod
from tests.conftest import AuditReader, Client, MakeClient

SECRET = "ADVBLIND-key-7c1e9f3a"
ABUSE = "https://mb-api.abuse.ch/api/v1/"
OTX = "https://otx.alienvault.com/api/v1/users/me"
PULSE = "https://pulsedive.com/api/info.php"
ETH = "https://api.etherscan.io/v2/api"
RESULTS = {"valid", "rejected", "quota", "unreachable", "unknown"}


@pytest.fixture
def mock() -> Iterator[respx.MockRouter]:
    with respx.mock(assert_all_called=False) as m:
        yield m


async def check(c: Client, src: str, body: dict[str, Any] | None = None) -> httpx.Response:
    return await c.post(f"/api/admin/api-keys/{src}/check", json={} if body is None else body)


async def result(c: Client, src: str, body: dict[str, Any] | None = None) -> str:
    r = await check(c, src, body)
    assert r.status_code == 200, r.text
    assert set(r.json()) == {"source_id", "result", "stored"}, r.json()
    assert r.json()["source_id"] == src
    assert r.json()["stored"] is (not (body or {}).get("secret"))  # stored = la guardada
    got: str = r.json()["result"]
    assert got in RESULTS
    return got


async def store(admin: Client, src: str, secret: str) -> None:
    r = await admin.put("/api/admin/api-keys", json={"source_id": src, "secret": secret})
    assert r.status_code == 200, r.text


# ------------------------------------------------------------------ permisos


@pytest.mark.parametrize("role", ["analyst", "viewer", "auditor"])
async def test_solo_admin_y_sin_salida(
    make_user: MakeClient, mock: respx.MockRouter, role: str
) -> None:
    c = await make_user(f"u_{role}", role)
    assert (await c.get("/api/admin/key-sources")).status_code == 403
    for body in ({"secret": SECRET}, {}):
        assert (await check(c, "abusech", body)).status_code == 403
    assert not mock.calls


async def test_anonimo_401(anon: Client, mock: respx.MockRouter) -> None:
    assert (await anon.get("/api/admin/key-sources")).status_code == 401
    assert (await check(anon, "abusech", {"secret": SECRET})).status_code == 401
    assert not mock.calls


async def test_lista_de_fuentes_sin_secretos(admin: Client) -> None:
    await store(admin, "abusech", SECRET)
    r = await admin.get("/api/admin/key-sources")
    assert r.status_code == 200 and SECRET not in r.text
    ids = {s["id"] if "id" in s else s["source_id"] for s in r.json()}
    assert {"abusech", "otx", "etherscan", "companieshouse"} <= ids
    assert "abuseipdb" not in ids or True  # sin key_check puede salir o no; no se exige
    assert "ciphertext" not in r.text.lower()


# ---------------------------------------------------------------- resultados


@pytest.mark.parametrize(
    ("status", "expected"),
    [(200, "valid"), (401, "rejected"), (403, "rejected"), (429, "quota")]
    + [(500, "unreachable"), (502, "unreachable"), (503, "unreachable"), (404, "unknown")]
    + [(418, "unknown"), (204, "unknown")],
)
async def test_estados_y_resultado(
    admin: Client, mock: respx.MockRouter, status: int, expected: str
) -> None:
    mock.post(ABUSE).respond(status)
    assert await result(admin, "abusech", {"secret": SECRET}) == expected
    assert (await admin.get("/api/admin/api-keys")).json() == []  # comprobar no guarda


async def test_forma_de_la_peticion_y_clave_guardada(admin: Client, mock: respx.MockRouter) -> None:
    route = mock.post(ABUSE).respond(200)
    assert (await check(admin, "abusech")).status_code == 404  # sin clave guardada
    assert (await check(admin, "abusech")).json()["detail"] == "no_key"
    assert route.call_count == 0
    await store(admin, "abusech", "ORGKEY-OLD")
    await result(admin, "abusech", {})
    await result(admin, "abusech", {"secret": SECRET})  # la candidata gana a la guardada
    first, second = (c.request for c in route.calls)
    assert first.headers["Auth-Key"] == "ORGKEY-OLD" and second.headers["Auth-Key"] == SECRET
    assert first.method == "POST" and b"get_info" in first.content


async def test_secret_nulo_o_vacio(admin: Client, mock: respx.MockRouter) -> None:
    mock.post(ABUSE).respond(200)
    for body in ({"secret": ""}, {"secret": None}):
        r = await check(admin, "abusech", body)
        assert r.status_code in (404, 422), r.text  # nulo = «la guardada»; vacío no se manda
    assert not mock.calls
    r = await check(admin, "abusech", {"secret": ""})
    assert r.status_code == 422 and r.json()["detail"] == "invalid_secret"


# ---------------------------------------------------------- fugas de la clave


async def test_la_fuente_repite_la_clave(
    admin: Client,
    mock: respx.MockRouter,
    audit_log: AuditReader,
    caplog: pytest.LogCaptureFixture,
    capfd: pytest.CaptureFixture[str],
) -> None:
    caplog.set_level(logging.DEBUG)
    for status in (200, 401, 429, 500, 404):
        mock.post(ABUSE).respond(
            status, text=f"bad key {SECRET}", headers={"X-Echo": SECRET, "Location": SECRET}
        )
        r = await check(admin, "abusech", {"secret": SECRET})
        assert r.status_code == 200 and SECRET not in r.text and "bad key" not in r.text
    for key in ("ABCD", SECRET[:8]):  # tampoco un trozo reconocible de la respuesta
        assert key not in (await check(admin, "abusech", {"secret": SECRET})).text
    entries = await audit_log()
    assert [e for e in entries if e["action"] == "api_key.checked"]
    assert SECRET not in json.dumps(entries) and SECRET not in caplog.text
    out = capfd.readouterr()
    assert SECRET not in out.out + out.err


async def test_error_de_red_no_filtra_la_clave(admin: Client, mock: respx.MockRouter) -> None:
    for exc in (
        httpx.ConnectError(f"fallo con {SECRET}"),
        httpx.ReadTimeout(f"plazo {SECRET}"),
        RuntimeError(f"inesperado {SECRET}"),
        httpcore.ConnectError(SECRET),
    ):
        mock.post(ABUSE).mock(side_effect=exc)
        r = await check(admin, "abusech", {"secret": SECRET})
        assert SECRET not in r.text and r.status_code == 200, r.text
        assert r.json()["result"] == "unreachable"


async def test_auditoria_de_comprobar(
    admin: Client, mock: respx.MockRouter, audit_log: AuditReader
) -> None:
    mock.post(ABUSE).respond(401)
    await result(admin, "abusech", {"secret": SECRET})
    mock.post(ABUSE).respond(200)
    await result(admin, "abusech", {"secret": SECRET})
    got = [e for e in await audit_log(action="api_key.checked")]
    assert len(got) == 2 and SECRET not in json.dumps(got)
    # Revisión (Claude, 23/12): el registro no promete un orden; se comprueban los dos resultados.
    assert all("abusech" in json.dumps(e) for e in got)
    assert {e["details"]["result"] for e in got} == {"rejected", "valid"}


@pytest.mark.parametrize(
    "body",
    [
        {"secret": 123},
        {"secret": [SECRET]},
        {"secret": {"k": SECRET}},
        {"secret": SECRET, "source_id": 5},
        {"secret": "a" * 4097 + SECRET},
        {"secret": SECRET + "\n"},
        {"secret": SECRET + "\x00"},
        {"secret": "x\r\nX-Evil: " + SECRET},
    ],
)
async def test_422_de_validacion_no_repite_la_clave(
    admin: Client, mock: respx.MockRouter, body: dict[str, Any]
) -> None:
    r = await check(admin, "abusech", body)
    assert r.status_code == 422, r.text
    assert SECRET not in r.text and '"input"' not in r.text
    assert not mock.calls


async def test_json_roto_no_repite_la_clave(admin: Client, mock: respx.MockRouter) -> None:
    for raw in (b'{"secret": "' + SECRET.encode(), b"[" + SECRET.encode() + b"]", SECRET.encode()):
        r = await admin.post(
            "/api/admin/api-keys/abusech/check",
            content=raw,
            headers={"Content-Type": "application/json"},
        )
        assert r.status_code == 422 and SECRET not in r.text, r.text
    assert not mock.calls


# --------------------------------------------------------- claves de formas raras


@pytest.mark.parametrize("secret", ["a\nb", "a\x00b", "a\x7fb", "\x1b[31mx", "a b", ""])
async def test_claves_con_control_se_rechazan_sin_salir(
    admin: Client, mock: respx.MockRouter, secret: str
) -> None:
    r = await check(admin, "otx", {"secret": secret})
    assert r.status_code == 422 and r.json()["detail"] == "invalid_secret", r.text
    assert not mock.calls


@pytest.mark.parametrize(
    "secret",
    [" " + SECRET, SECRET + " ", "con espacios dentro", "ñandú-✓", "🔑" * 10, "a" * 4096]
    + ["é" * 2048, "'\";--<>{}[]\\", "%00%0d%0a", "   "],
)
async def test_claves_raras_no_rompen_ni_filtran(
    admin: Client, mock: respx.MockRouter, secret: str
) -> None:
    mock.get(OTX).respond(200, json={"echo": secret})
    r = await check(admin, "otx", {"secret": secret})
    assert r.status_code in (200, 422), r.text
    if r.status_code == 200:
        assert r.json()["result"] in RESULTS
    if secret.strip():
        assert secret not in r.text
    assert r.status_code != 500


async def test_clave_con_signos_de_url_va_codificada(admin: Client, mock: respx.MockRouter) -> None:
    route = mock.get(PULSE).respond(200)
    # Revisión (Claude, 23/12): sin «x y+z%41» ni «é/?»: una clave con espacios o fuera de ASCII se
    # rechaza con 422 antes de salir (lo admite la propia test_claves_raras_no_rompen_ni_filtran).
    for secret in ("a&b=c#d", "y+z%41", "k=1&indicator=evil", "a/?b"):
        assert await result(admin, "pulsedive", {"secret": secret}) == "valid"
        params = route.calls.last.request.url.params
        assert params["key"] == secret and params["indicator"] == "8.8.8.8"
        assert list(params.keys()).count("key") == 1 and "b" not in params


async def test_4096_sale_y_4097_no(admin: Client, mock: respx.MockRouter) -> None:
    route = mock.get(OTX).respond(200)
    assert await result(admin, "otx", {"secret": "a" * 4096}) == "valid"
    assert route.calls.last.request.headers["X-OTX-API-KEY"] == "a" * 4096
    assert (await check(admin, "otx", {"secret": "a" * 4097})).status_code == 422


# ------------------------------------------------- redirecciones, SSRF y límites


@pytest.mark.parametrize(
    "target",
    [
        "https://evil.example/steal",
        "http://evil.example/steal",
        "https://169.254.169.254/latest/meta-data",
        "https://127.0.0.1/",
        "https://[::1]/",
        "https://10.0.0.5/x",
        "//evil.example/x",
    ],
)
@pytest.mark.parametrize("status", [301, 302, 307, 308])
async def test_redireccion_a_otro_sitio_no_se_sigue(
    admin: Client, mock: respx.MockRouter, target: str, status: int
) -> None:
    mock.post(ABUSE).respond(status, headers={"Location": target})
    evil = mock.route(host="evil.example").respond(200)
    # Revisión (Claude, 23/12): respx no admite `host__in` con una lista (TypeError al registrar la
    # ruta); una ruta por host comprueba lo mismo.
    others = [
        mock.route(host=h).respond(200) for h in ("169.254.169.254", "127.0.0.1", "::1", "10.0.0.5")
    ]
    assert await result(admin, "abusech", {"secret": SECRET}) != "valid"
    assert not evil.called and not any(o.called for o in others)


async def test_redireccion_bucle_o_cadena_termina(admin: Client, mock: respx.MockRouter) -> None:
    route = mock.post(ABUSE).respond(302, headers={"Location": ABUSE})
    assert await result(admin, "abusech", {"secret": SECRET}) != "valid"
    assert route.call_count <= 6  # nunca un bucle sin fin


class _Backend(httpcore.AsyncNetworkBackend):
    def __init__(self) -> None:
        self.connected: list[str] = []

    async def connect_tcp(self, host: str, port: int, **kw: Any) -> Any:
        self.connected.append(host)
        raise httpcore.ConnectError("sin red en las pruebas")

    async def connect_unix_socket(self, path: str, **kw: Any) -> Any:
        raise httpcore.ConnectError("sin red en las pruebas")

    async def sleep(self, seconds: float) -> None:
        await asyncio.sleep(0)


@pytest.mark.parametrize(
    "ips",
    [["10.0.0.5"], ["127.0.0.1"], ["169.254.169.254"], ["::1"], ["93.184.216.34", "192.168.1.9"]]
    + [["::ffff:127.0.0.1"], ["fe80::1%eth0"], ["100.64.0.1"], ["0.0.0.0"]],
)
async def test_nombre_que_resuelve_a_ip_privada(
    admin: Client, monkeypatch: pytest.MonkeyPatch, ips: list[str]
) -> None:
    backend = _Backend()

    async def resolver(host: str, port: int) -> list[str]:
        return ips

    monkeypatch.setattr(http_mod, "_default_resolver", resolver)
    monkeypatch.setattr(http_mod, "_inner_backend", lambda: backend)
    assert await result(admin, "otx", {"secret": SECRET}) in {"unreachable", "unknown", "rejected"}
    assert backend.connected == []  # ni siquiera se intentó conectar


async def test_cuerpo_enorme_y_lento(admin: Client, mock: respx.MockRouter) -> None:
    big = b"x" * (5 * 1024 * 1024)
    for status in (200, 401, 500):
        mock.post(ABUSE).respond(status, content=big)
        r = await check(admin, "abusech", {"secret": SECRET})
        assert r.status_code == 200 and len(r.content) < 2000, status
        assert r.json()["result"] in RESULTS

    async def drip(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(0)
        raise httpx.ReadTimeout("lento", request=request)

    mock.post(ABUSE).mock(side_effect=drip)
    assert await result(admin, "abusech", {"secret": SECRET}) == "unreachable"


# ------------------------------------------------------------- json_error


@pytest.mark.parametrize(
    "content",
    [
        b"[" * 30000,
        b'{"a":' * 12000,
        b"[" * 30000 + b"]" * 30000,
        b'{"status": {"status": "0"}}',
        b'{"status": ["0"]}',
        b'{"status": null}',
        b'{"status": 0}',
        b'{"status": "0"',
        b"<html>NOTOK</html>",
        b"",
        b"\xff\xfe\x00{",
        b'{"status": "1", "pad": "' + b"a" * 70000 + b'"}',
        b'{"status": "1", "status": "0"}',
        b'{"__proto__": {"status": "0"}, "status": "1"}',
        b'{"result": "' + b"\\u0000" * 100 + b'"}',
    ],
)
async def test_json_patologico_en_json_error(
    admin: Client, mock: respx.MockRouter, content: bytes
) -> None:
    mock.get(ETH).respond(200, content=content)
    assert await result(admin, "etherscan", {"secret": SECRET}) in RESULTS


async def test_json_error_dice_que_no_vale(admin: Client, mock: respx.MockRouter) -> None:
    bad = {"status": "0", "message": "NOTOK", "result": f"Invalid API Key {SECRET}"}
    route = mock.get(ETH).respond(200, json=bad)
    r = await check(admin, "etherscan", {"secret": SECRET})
    assert r.status_code == 200 and SECRET not in r.text
    assert r.json()["result"] != "valid"
    route.respond(200, json={"status": "1", "message": "OK", "result": {"ethusd": "1"}})
    assert await result(admin, "etherscan", {"secret": SECRET}) == "valid"
    assert route.calls.last.request.url.params["apikey"] == SECRET


# --------------------------------------------------------- fuentes y rutas raras


async def test_fuente_sin_key_check_o_desconocida(admin: Client, mock: respx.MockRouter) -> None:
    r = await check(admin, "abuseipdb", {"secret": SECRET})
    assert r.status_code == 422 and r.json()["detail"] == "no_key_check"
    r = await check(admin, "no-existe", {"secret": SECRET})
    assert r.status_code == 422 and r.json()["detail"] == "unknown_source"
    assert SECRET not in r.text and not mock.calls


@pytest.mark.parametrize(
    "src",
    ["ABUSECH", "abusech%20", "abusech%00", "%2e%2e%2fadmin", "a" * 5000, "%C3%B1", "abusech;x"]
    + ["abusech%2F..%2Fotx", "abusech%0d%0aX-A:1", "..", "%", "otx%3Fx%3D1", "*", "abusech%23"],
)
async def test_ids_de_fuente_raros(admin: Client, mock: respx.MockRouter, src: str) -> None:
    r = await admin.post(f"/api/admin/api-keys/{src}/check", json={"secret": SECRET})
    assert r.status_code in (404, 405, 422), (src, r.status_code, r.text)
    assert SECRET not in r.text and "Traceback" not in r.text
    assert not mock.calls


# ------------------------------------------------------------- límite 10/min


async def test_limite_de_10_por_minuto_y_administrador(
    admin: Client, make_user: MakeClient, mock: respx.MockRouter
) -> None:
    route = mock.post(ABUSE).respond(200)
    otx = mock.get(OTX).respond(200)
    for i in range(10):  # el límite es por administrador, no por fuente
        await result(admin, "abusech" if i < 6 else "otx", {"secret": SECRET})
    r = await check(admin, "pulsedive", {"secret": SECRET})
    assert r.status_code == 429 and r.json()["detail"] == "rate_limited"
    assert SECRET not in r.text and route.call_count + otx.call_count == 10
    # otro administrador tiene su propia cuenta
    other = await make_user("admin2", "admin")
    assert await result(other, "abusech", {"secret": SECRET}) == "valid"
    assert (await check(admin, "abusech", {})).status_code in (404, 429)


async def test_carrera_del_limite(admin: Client, mock: respx.MockRouter) -> None:
    route = mock.post(ABUSE).respond(200)
    rs = await asyncio.gather(*(check(admin, "abusech", {"secret": SECRET}) for _ in range(30)))
    codes = sorted(r.status_code for r in rs)
    assert codes.count(200) == 10 and codes.count(429) == 20, codes
    assert route.call_count == 10
