"""Pruebas adversariales de F6-10 (VirusTotal) y F6-11 (AbuseIPDB).

Escritas contra REQUIREMENTS.md y la documentación oficial de las APIs, sin ver la implementación.
"""

from __future__ import annotations

import base64
import ipaddress
from typing import Any

import httpx
import pytest
import respx
from core_tests_helpers import spec
from f6_e2_helpers import flat, values_of

from rastro_sdk import InEntity
from rastro_sdk.testing import FakeContext

KEY = "fake-test-key-virustotal"
VT = {
    "hash": ("core.virustotal.hash", "rastro.SHA256Hash", "a" * 64),
    "domain": ("core.virustotal.domain", "rastro.Domain", "ejemplo.com"),
    "ip": ("core.virustotal.ip", "rastro.IPv4Address", "192.0.2.1"),
    "url": ("core.virustotal.url", "rastro.URL", "https://ejemplo.com/a?b=c"),
}
ATTRS: dict[str, Any] = {
    "last_analysis_stats": {"malicious": 7, "harmless": 61, "suspicious": 2, "undetected": 11},
    "reputation": -13,
    "last_analysis_date": 1700000000,
}
ABUSE = "core.abuseipdb.ip"


async def call(
    tid: str, type_id: str, value: str, *, key: str | None = KEY, limit: int = 20
) -> tuple[list[Any], FakeContext, BaseException | None]:
    s = spec(tid)
    async with httpx.AsyncClient() as http:
        ctx = FakeContext(limit=limit, api_key=key, settings=s.settings_defaults(), http=http)
        try:
            out = await s.func(InEntity(type_id, value, {}, "e1"), ctx)
        except Exception as exc:
            return [], ctx, exc
    return list(out), ctx, None


def no_leak(out: list[Any], ctx: FakeContext, exc: BaseException | None) -> bool:
    texts = [msg for _, msg in ctx.logs] + [u for _, u in ctx.raws] + [str(exc or "")]
    texts += [str(v) for o in out for v in flat(o.properties)] + [o.value for o in out]
    return all(KEY not in t for t in texts)


def vt_route(attrs: dict[str, Any] | None = None, status: int = 200, text: str = "") -> respx.Route:
    resp = (
        httpx.Response(status, text=text)
        if text
        else httpx.Response(
            status, json={"data": {"attributes": attrs if attrs is not None else ATTRS}}
        )
    )
    return respx.route(host="www.virustotal.com").mock(return_value=resp)


# ---------- contrato ----------


@pytest.mark.parametrize("kind", VT)
def test_vt_contrato(kind: str) -> None:
    """F6-10 y F6-01: pasivos, con clave obligatoria `virustotal` y aviso de uso no comercial."""
    s = spec(VT[kind][0])
    assert s.active is False and s.requires_api_key == "virustotal"
    assert s.disclaimer and "comercial" in s.disclaimer.lower()


def test_abuse_contrato() -> None:
    s = spec(ABUSE)
    assert s.active is False and s.requires_api_key == "abuseipdb" and not s.personal_data


# ---------- VirusTotal ----------


@respx.mock
@pytest.mark.parametrize("kind", VT)
async def test_vt_una_peticion_con_cabecera_y_enriquece_la_entrada(kind: str) -> None:
    tid, type_id, value = VT[kind]
    route = vt_route()
    out, ctx, exc = await call(tid, type_id, value)
    assert exc is None
    assert route.call_count == 1
    assert route.calls.last.request.headers["x-apikey"] == KEY
    own = [o for o in out if (o.type_id, o.value) == (type_id, value)]
    assert len(own) == 1
    props = flat(own[0].properties)
    assert 7 in props and -13 in props
    assert KEY not in str(route.calls.last.request.url)
    assert no_leak(out, ctx, exc)


@respx.mock
async def test_vt_hash_ruta_files() -> None:
    route = vt_route()
    await call(*VT["hash"])
    assert route.calls.last.request.url.path == "/api/v3/files/" + "a" * 64


@respx.mock
@pytest.mark.parametrize("kind", ["hash", "domain", "ip", "url"])
async def test_vt_sin_clave_da_error_sin_peticion(kind: str) -> None:
    route = vt_route()
    out, _, exc = await call(*VT[kind], key=None)
    assert exc is not None and out == [] and route.call_count == 0
    assert "clave" in str(exc).lower() or "key" in str(exc).lower()


@respx.mock
@pytest.mark.parametrize("key", [""])
async def test_vt_clave_vacia_equivale_a_no_tener(key: str) -> None:
    route = vt_route()
    out, _, exc = await call(*VT["ip"], key=key)
    assert exc is not None and out == [] and route.call_count == 0


def url_id(url: str) -> str:
    return base64.urlsafe_b64encode(url.encode()).decode().rstrip("=")


RAROS = [
    "https://ejemplo.com/?q=>>>???",  # produce '+' y '/' en base64 estándar
    "https://ejemplo.com/a",
    "https://ejemplo.com/ab",
    "https://ejemplo.com/abc",
    "http://ejemplo.com/ñandú?x=á~~~",
    # sin «u:p@» desde el escaneo de F6b-2 (F1): usuario y contraseña ya no van a VirusTotal
    # (lo prueba test_f6b2_sec_vt_userinfo.py)
    "https://ejemplo.com:8443/p%20q?a=1&b=2#frag",
]


def test_vt_las_urls_de_prueba_cubren_guion_barra_baja_y_relleno() -> None:
    """Precondición: el conjunto de URL ejercita '-', '_' y el relleno '='."""
    raw = [base64.urlsafe_b64encode(u.encode()).decode() for u in RAROS]
    assert any("-" in r for r in raw) and any("_" in r for r in raw)
    assert any(r.endswith("=") for r in raw) and any(not r.endswith("=") for r in raw)


@respx.mock
@pytest.mark.parametrize("url", RAROS)
async def test_vt_url_id_es_base64_urlsafe_sin_relleno(url: str) -> None:
    route = vt_route()
    out, _, exc = await call("core.virustotal.url", "rastro.URL", url)
    assert exc is None and route.call_count == 1
    path = route.calls.last.request.url.raw_path.decode()
    assert path == "/api/v3/urls/" + url_id(url)
    assert "=" not in path and "+" not in path
    assert [o.value for o in out] == [url]


@respx.mock
async def test_vt_dominio_ips_de_last_dns_records() -> None:
    route = vt_route(
        {
            **ATTRS,
            "last_dns_records": [
                {"type": "A", "value": "192.0.2.10", "ttl": 60},
                {"type": "A", "value": "192.0.2.10"},
                {"type": "AAAA", "value": "2001:db8::1"},
                {"type": "MX", "value": "mail.ejemplo.com", "priority": 10},
                {"type": "NS", "value": "ns1.ejemplo.com"},
                {"type": "A", "value": "999.1.1.1"},
                {"type": "A", "value": "no-es-ip"},
                {"type": "TXT", "value": "v=spf1 192.0.2.99"},
                {"type": "A"},
                {},
            ],
        }
    )
    out, _, exc = await call(*VT["domain"])
    assert exc is None and route.call_count == 1
    assert values_of(out, "rastro.IPv4Address") == ["192.0.2.10"]
    assert values_of(out, "rastro.IPv6Address") == ["2001:db8::1"]
    assert all(o.link_label == "resuelve (VT)" for o in out if o.type_id != "rastro.Domain")
    assert [o.type_id for o in out].count("rastro.Domain") == 1


@respx.mock
@pytest.mark.parametrize("records", [None, [], "texto", [None, 3, "x"], {"A": "1.1.1.1"}])
async def test_vt_dominio_last_dns_records_raros(records: Any) -> None:
    vt_route({**ATTRS, "last_dns_records": records})
    out, _, exc = await call(*VT["domain"])
    assert exc is None and len(out) == 1


@respx.mock
async def test_vt_dominio_respeta_el_limite() -> None:
    recs = [{"type": "A", "value": f"192.0.2.{i}"} for i in range(1, 60)]
    vt_route({**ATTRS, "last_dns_records": recs})
    out, _, exc = await call(*VT["domain"], limit=4)
    assert exc is None and len(values_of(out, "rastro.IPv4Address")) <= 4


@respx.mock
@pytest.mark.parametrize(("asn", "owner"), [(15169, "GOOGLE"), (64512, None)])
async def test_vt_ip_da_su_as(asn: Any, owner: str | None) -> None:
    vt_route({**ATTRS, "asn": asn, "as_owner": owner})
    out, _, exc = await call(*VT["ip"])
    assert exc is None
    ases = [o for o in out if o.type_id == "rastro.AS"]
    assert len(ases) == 1 and ases[0].link_label == "AS (VT)"
    assert str(asn) in ases[0].value


@respx.mock
@pytest.mark.parametrize("asn", [None, "", "no-numero", -1])
async def test_vt_ip_sin_as_valido_no_inventa(asn: Any) -> None:
    vt_route({**ATTRS, "asn": asn})
    out, _, exc = await call(*VT["ip"])
    assert exc is None
    assert [o for o in out if o.type_id == "rastro.AS"] == [] or asn == -1


@respx.mock
@pytest.mark.parametrize("kind", VT)
async def test_vt_404_da_cero_resultados(kind: str) -> None:
    route = vt_route(status=404, text='{"error":{"code":"NotFoundError"}}')
    out, ctx, exc = await call(*VT[kind])
    assert exc is None and out == [] and route.call_count == 1
    assert no_leak(out, ctx, exc)


@respx.mock
@pytest.mark.parametrize(
    ("status", "palabras"),
    [(401, ("clave", "key")), (403, ("clave", "key")), (429, ("cuota", "límite", "limite", "429"))],
)
@pytest.mark.parametrize("kind", ["hash", "ip"])
async def test_vt_errores_de_clave_o_cuota_se_explican_sin_filtrar(
    kind: str, status: int, palabras: tuple[str, ...]
) -> None:
    route = vt_route(status=status, text=f'{{"error":{{"message":"bad key {KEY}"}}}}')
    out, ctx, exc = await call(*VT[kind])
    assert exc is not None and out == [] and route.call_count == 1
    assert any(p in str(exc).lower() for p in palabras)
    assert no_leak(out, ctx, exc)


@respx.mock
@pytest.mark.parametrize("status", [400, 500, 502])
async def test_vt_otros_errores_no_filtran_la_clave(status: int) -> None:
    vt_route(status=status, text=f"Authorization failure for {KEY}")
    out, ctx, exc = await call(*VT["domain"])
    assert exc is not None and out == []
    assert no_leak(out, ctx, exc)


@respx.mock
@pytest.mark.parametrize("body", [b"", b"no json", b"[]", b'{"data":null}', b'{"data":{}}'])
async def test_vt_respuesta_rara_no_rompe_ni_filtra(body: bytes) -> None:
    respx.route(host="www.virustotal.com").mock(return_value=httpx.Response(200, content=body))
    out, ctx, exc = await call(*VT["ip"])
    assert no_leak(out, ctx, exc)
    assert exc is not None or all(o.value == VT["ip"][2] or o.type_id == "rastro.AS" for o in out)


@respx.mock
async def test_vt_estadisticas_parciales_o_con_tipos_raros() -> None:
    vt_route({"last_analysis_stats": {"malicious": "3", "harmless": None}, "reputation": None})
    out, _, exc = await call(*VT["hash"])
    assert exc is None and len(out) <= 1


# ---------- AbuseIPDB ----------

DATA = {
    "ipAddress": "203.0.113.9",
    "abuseConfidenceScore": 87,
    "totalReports": 12,
    "numDistinctUsers": 4,
    "lastReportedAt": "2024-05-01T10:00:00+00:00",
    "usageType": "Data Center/Web Hosting/Transit",
    "isp": "ACME Hosting",
    "domain": "acme.example",
    "countryCode": "ES",
    "isTor": True,
    "isWhitelisted": False,
}


def abuse_route(
    data: dict[str, Any] | None = None, status: int = 200, text: str = ""
) -> respx.Route:
    resp = (
        httpx.Response(status, text=text)
        if text
        else httpx.Response(status, json={"data": data if data is not None else DATA})
    )
    return respx.route(host="api.abuseipdb.com").mock(return_value=resp)


@respx.mock
@pytest.mark.parametrize(
    ("type_id", "ip"),
    [
        ("rastro.IPv4Address", "203.0.113.9"),
        ("rastro.IPv6Address", "2001:db8::1"),
        ("rastro.IPv6Address", "2001:DB8:0:0:0:0:0:ABCD"),
    ],
)
async def test_abuse_cabeceras_parametros_y_enriquecimiento(type_id: str, ip: str) -> None:
    route = abuse_route({**DATA, "ipAddress": ip})
    out, ctx, exc = await call(ABUSE, type_id, ip)
    assert exc is None and route.call_count == 1
    req = route.calls.last.request
    assert req.headers["Key"] == KEY and req.headers["Accept"] == "application/json"
    assert ipaddress.ip_address(req.url.params["ipAddress"]) == ipaddress.ip_address(ip)
    assert req.url.params["maxAgeInDays"] == "90"
    assert KEY not in str(req.url)
    assert [(o.type_id, o.value) for o in out] == [(type_id, ip)]
    props = flat(out[0].properties)
    for expected in (87, 12, 4, "ACME Hosting", "acme.example", "ES"):
        assert expected in props
    assert any("2024-05-01" in str(p) for p in props)
    assert any("Data Center" in str(p) for p in props)
    assert no_leak(out, ctx, exc)


@respx.mock
async def test_abuse_tor_y_lista_blanca_son_campos_distintos() -> None:
    abuse_route({**DATA, "isTor": True, "isWhitelisted": False})
    a, _, _ = await call(ABUSE, "rastro.IPv4Address", "203.0.113.9")
    respx.clear()
    abuse_route({**DATA, "isTor": False, "isWhitelisted": True})
    b, _, _ = await call(ABUSE, "rastro.IPv4Address", "203.0.113.9")
    assert a[0].properties != b[0].properties
    assert len(a[0].properties) == len(b[0].properties)


@respx.mock
async def test_abuse_sin_clave_da_error_sin_peticion() -> None:
    route = abuse_route()
    out, _, exc = await call(ABUSE, "rastro.IPv4Address", "203.0.113.9", key=None)
    assert exc is not None and out == [] and route.call_count == 0


@respx.mock
@pytest.mark.parametrize(
    ("status", "palabras"),
    [
        (401, ("clave", "key")),
        (403, ("clave", "key")),
        (422, ("petici", "ip", "inválid", "invalid")),
        (429, ("cuota", "límite", "limite", "429")),
    ],
)
async def test_abuse_errores_explicados_sin_filtrar_la_clave(
    status: int, palabras: tuple[str, ...]
) -> None:
    abuse_route(status=status, text=f'{{"errors":[{{"detail":"Key {KEY} denied"}}]}}')
    out, ctx, exc = await call(ABUSE, "rastro.IPv4Address", "203.0.113.9")
    assert exc is not None and out == []
    assert any(p in str(exc).lower() for p in palabras)
    assert no_leak(out, ctx, exc)


@respx.mock
async def test_abuse_429_con_retry_after_no_filtra_ni_espera_sin_fin() -> None:
    respx.route(host="api.abuseipdb.com").mock(
        return_value=httpx.Response(429, headers={"Retry-After": "3600"}, json={"errors": []})
    )
    out, ctx, exc = await call(ABUSE, "rastro.IPv4Address", "203.0.113.9")
    assert exc is not None and out == [] and no_leak(out, ctx, exc)


@respx.mock
@pytest.mark.parametrize("body", [b"", b"nada", b"{}", b'{"data":null}', b'{"data":[]}'])
async def test_abuse_respuesta_rara_no_rompe(body: bytes) -> None:
    respx.route(host="api.abuseipdb.com").mock(return_value=httpx.Response(200, content=body))
    out, ctx, exc = await call(ABUSE, "rastro.IPv4Address", "203.0.113.9")
    assert no_leak(out, ctx, exc)
    assert exc is not None or len(out) <= 1


@respx.mock
async def test_abuse_campos_ausentes_o_nulos() -> None:
    abuse_route({"ipAddress": "203.0.113.9", "abuseConfidenceScore": 0, "lastReportedAt": None})
    out, _, exc = await call(ABUSE, "rastro.IPv4Address", "203.0.113.9")
    assert exc is None and len(out) == 1 and 0 in flat(out[0].properties)
    assert values_of(out, "rastro.IPv4Address") == ["203.0.113.9"]
