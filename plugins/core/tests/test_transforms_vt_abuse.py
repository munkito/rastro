"""VirusTotal v3 y AbuseIPDB v2 con respuestas grabadas (respx), sin red y con claves falsas."""

from __future__ import annotations

import base64
import json
from typing import Any

import httpx
import pytest
import respx
from core_tests_helpers import spec

from rastro_sdk import InEntity
from rastro_sdk.testing import FakeContext

KEY = "fake-test-key-vt-abuse"
VT = "https://www.virustotal.com/api/v3"
ABUSE = "https://api.abuseipdb.com/api/v2/check"
SHA256 = "a" * 64
STATS = {"malicious": 5, "suspicious": 1, "harmless": 60, "undetected": 10, "timeout": 0}
ERR_BODY = {"error": {"code": "X", "message": "detalle"}}


async def go(
    tid: str, type_id: str, value: str, *, key: str | None = KEY, limit: int = 12
) -> tuple[list[Any], FakeContext]:
    s = spec(tid)
    async with httpx.AsyncClient() as http:
        ctx = FakeContext(limit=limit, api_key=key, http=http)
        out = await s.func(InEntity(type_id, value, {}, "e1"), ctx)
    return list(out), ctx


def vt_obj(**attrs: Any) -> dict[str, Any]:
    return {"data": {"attributes": attrs}}


# ---------------------------------------------------------------- declaración


@pytest.mark.parametrize(
    "tid",
    [
        "core.virustotal.hash",
        "core.virustotal.domain",
        "core.virustotal.ip",
        "core.virustotal.url",
        "core.abuseipdb.ip",
    ],
)
def test_declaracion_con_clave_y_desactivado(tid: str) -> None:
    s = spec(tid)
    assert s.active is False and s.personal_data is False
    assert s.requires_api_key == tid.split(".")[1]
    assert s.cache_ttl == 86400


def test_limites_y_aviso() -> None:
    assert spec("core.virustotal.ip").rate_limit == "4/m"
    assert spec("core.abuseipdb.ip").rate_limit == "1/s"
    assert "no comercial" in (spec("core.virustotal.hash").disclaimer or "")
    assert set(spec("core.virustotal.hash").inputs) >= {"rastro.Hash", "rastro.SHA256Hash"}


# ---------------------------------------------------------------- VirusTotal


@respx.mock
@pytest.mark.parametrize("type_id", ["rastro.Hash", "rastro.MD5Hash", "rastro.SHA256Hash"])
async def test_hash_enriquece_la_entrada(type_id: str) -> None:
    value = SHA256.upper() if type_id == "rastro.SHA256Hash" else SHA256
    route = respx.get(f"{VT}/files/{SHA256}").respond(
        json=vt_obj(
            last_analysis_stats=STATS,
            reputation=-3,
            last_analysis_date=1700000000,
            type_description="Win32 EXE",
            meaningful_name="mal.exe",
            size=1234,
        )
    )
    out, ctx = await go("core.virustotal.hash", type_id, value)
    assert route.calls.last.request.headers["x-apikey"] == KEY
    assert len(out) == 1
    e = out[0]
    assert (e.type_id, e.value) == (type_id, value)
    assert e.properties["vt_malicious"] == 5
    assert e.properties["vt_suspicious"] == 1
    assert e.properties["vt_harmless"] == 60
    assert e.properties["vt_undetected"] == 10
    assert e.properties["vt_reputation"] == -3
    assert e.properties["vt_last_analysis"].startswith("2023-11-14T22:13:20")
    assert e.properties["vt_type_description"] == "Win32 EXE"
    assert e.properties["vt_meaningful_name"] == "mal.exe"
    assert e.properties["vt_size"] == 1234
    assert len(ctx.raws) == 1 and ctx.raws[0][1] == f"{VT}/files/{SHA256}"


async def test_hash_invalido_no_hace_peticion() -> None:
    with respx.mock(assert_all_called=False) as m:
        with pytest.raises(Exception, match="no es un hash"):
            await go("core.virustotal.hash", "rastro.Hash", "../../x")
        assert m.calls.call_count == 0


@respx.mock
async def test_campos_opcionales_ausentes_no_dejan_huecos() -> None:
    respx.get(f"{VT}/files/{SHA256}").respond(json=vt_obj())
    out, _ = await go("core.virustotal.hash", "rastro.SHA256Hash", SHA256)
    assert out[0].properties == {}
    respx.get(f"{VT}/files/{'b' * 64}").respond(json={"data": {}})
    out, _ = await go("core.virustotal.hash", "rastro.SHA256Hash", "b" * 64)
    assert out[0].properties == {}


@respx.mock
async def test_dominio_enriquece_y_enlaza_ips() -> None:
    route = respx.get(f"{VT}/domains/ejemplo.com").respond(
        json=vt_obj(
            last_analysis_stats=STATS,
            reputation=7,
            registrar="Reg SA",
            creation_date=1500000000,
            last_dns_records=[
                {"type": "A", "value": "192.0.2.1", "ttl": 60},
                {"type": "A", "value": "192.0.2.1"},
                {"type": "AAAA", "value": "2001:db8::1"},
                {"type": "MX", "value": "mail.ejemplo.com"},
                {"type": "A", "value": "no-ip"},
                "basura",
            ],
        )
    )
    out, ctx = await go("core.virustotal.domain", "rastro.Domain", "Ejemplo.COM.")
    assert route.calls.last.request.headers["x-apikey"] == KEY
    assert (out[0].type_id, out[0].value) == ("rastro.Domain", "Ejemplo.COM.")
    assert out[0].properties["vt_registrar"] == "Reg SA"
    assert out[0].properties["vt_creation_date"].startswith("2017-07-14")
    rest = [(e.type_id, e.value, e.link_label) for e in out[1:]]
    assert sorted(rest) == [
        ("rastro.IPv4Address", "192.0.2.1", "resuelve (VT)"),
        ("rastro.IPv6Address", "2001:db8::1", "resuelve (VT)"),
    ]
    assert len(ctx.raws) == 1


@respx.mock
async def test_dominio_respeta_el_limite_y_conserva_la_entrada() -> None:
    recs = [{"type": "A", "value": f"192.0.2.{i}"} for i in range(1, 9)]
    respx.get(f"{VT}/domains/ejemplo.com").respond(json=vt_obj(last_dns_records=recs))
    out, _ = await go("core.virustotal.domain", "rastro.Domain", "ejemplo.com", limit=3)
    assert len(out) == 3 and out[0].type_id == "rastro.Domain"


@respx.mock
async def test_ip_enriquece_y_enlaza_el_as() -> None:
    respx.get(f"{VT}/ip_addresses/192.0.2.9").respond(
        json=vt_obj(
            last_analysis_stats=STATS, as_owner="Cloudflare", asn=13335, country="US", reputation=0
        )
    )
    out, _ = await go("core.virustotal.ip", "rastro.IPv4Address", "192.0.2.9")
    assert out[0].properties["vt_as_owner"] == "Cloudflare"
    assert out[0].properties["vt_asn"] == 13335
    assert out[0].properties["vt_country"] == "US"
    assert out[0].properties["vt_reputation"] == 0
    assert [(e.type_id, e.value, e.link_label) for e in out[1:]] == [
        ("rastro.AS", "AS13335", "AS (VT)")
    ]


@respx.mock
async def test_ip_v6_y_sin_as() -> None:
    respx.get(f"{VT}/ip_addresses/2001:db8::1").respond(json=vt_obj(last_analysis_stats=STATS))
    out, _ = await go("core.virustotal.ip", "rastro.IPv6Address", "2001:DB8::1")
    assert len(out) == 1 and out[0].type_id == "rastro.IPv6Address"


async def test_ip_invalida() -> None:
    with pytest.raises(Exception, match="no es una IP"):
        await go("core.virustotal.ip", "rastro.IPv4Address", "300.1.1.1")


@respx.mock
async def test_url_usa_base64_urlsafe_sin_relleno() -> None:
    url = "https://ejemplo.com/a?b=c&d=ñ~?>"
    uid = base64.urlsafe_b64encode(url.encode()).decode().rstrip("=")
    assert "=" not in uid and "+" not in uid and "/" not in uid
    route = respx.get(f"{VT}/urls/{uid}").respond(
        json=vt_obj(last_analysis_stats=STATS, reputation=2)
    )
    out, _ = await go("core.virustotal.url", "rastro.URL", url)
    assert route.called
    assert (out[0].type_id, out[0].value) == ("rastro.URL", url)
    assert out[0].properties["vt_malicious"] == 5


@respx.mock
@pytest.mark.parametrize(
    ("tid", "type_id", "value", "path"),
    [
        ("core.virustotal.hash", "rastro.SHA256Hash", SHA256, f"/files/{SHA256}"),
        ("core.virustotal.domain", "rastro.Domain", "x.example", "/domains/x.example"),
        ("core.virustotal.ip", "rastro.IPv4Address", "192.0.2.1", "/ip_addresses/192.0.2.1"),
    ],
)
async def test_404_es_sin_datos(tid: str, type_id: str, value: str, path: str) -> None:
    respx.get(VT + path).respond(404, json=ERR_BODY)
    out, ctx = await go(tid, type_id, value)
    assert out == []
    assert any(level == "info" for level, _ in ctx.logs)


@respx.mock
@pytest.mark.parametrize(
    ("code", "texto"), [(401, "rechazada"), (403, "rechazada"), (429, "cuota")]
)
async def test_vt_errores_de_clave_y_cuota(code: int, texto: str) -> None:
    respx.get(f"{VT}/ip_addresses/192.0.2.1").respond(code, json=ERR_BODY)
    with pytest.raises(Exception, match=texto) as ei:
        await go("core.virustotal.ip", "rastro.IPv4Address", "192.0.2.1")
    assert KEY not in str(ei.value)


@respx.mock
async def test_vt_error_generico_y_json_malo() -> None:
    respx.get(f"{VT}/ip_addresses/192.0.2.1").respond(502)
    with pytest.raises(Exception, match="502"):
        await go("core.virustotal.ip", "rastro.IPv4Address", "192.0.2.1")
    respx.get(f"{VT}/ip_addresses/192.0.2.2").respond(200, content=b"<html>")
    with pytest.raises(Exception, match="JSON"):
        await go("core.virustotal.ip", "rastro.IPv4Address", "192.0.2.2")
    respx.get(f"{VT}/ip_addresses/192.0.2.3").respond(200, json=[1])
    with pytest.raises(Exception, match="inesperada"):
        await go("core.virustotal.ip", "rastro.IPv4Address", "192.0.2.3")


async def test_sin_clave_no_hace_peticion() -> None:
    with respx.mock(assert_all_called=False) as m:
        for tid, t, v in [
            ("core.virustotal.ip", "rastro.IPv4Address", "192.0.2.1"),
            ("core.abuseipdb.ip", "rastro.IPv4Address", "192.0.2.1"),
        ]:
            with pytest.raises(Exception, match="falta la clave"):
                await go(tid, t, v, key=None)
        assert m.calls.call_count == 0


# ---------------------------------------------------------------- AbuseIPDB

ABUSE_OK = {
    "data": {
        "ipAddress": "118.25.6.39",
        "isPublic": True,
        "ipVersion": 4,
        "isWhitelisted": False,
        "abuseConfidenceScore": 100,
        "countryCode": "CN",
        "usageType": "Data Center/Web Hosting/Transit",
        "isp": "Tencent Cloud",
        "domain": "tencent.com",
        "hostnames": [],
        "isTor": False,
        "totalReports": 12,
        "numDistinctUsers": 4,
        "lastReportedAt": "2018-12-20T20:55:14+00:00",
    }
}


@respx.mock
async def test_abuseipdb_enriquece_la_ip() -> None:
    route = respx.get(ABUSE).respond(json=ABUSE_OK)
    out, ctx = await go("core.abuseipdb.ip", "rastro.IPv4Address", "118.25.6.39")
    req = route.calls.last.request
    assert req.headers["Key"] == KEY and req.headers["Accept"] == "application/json"
    assert req.url.params["ipAddress"] == "118.25.6.39"
    assert req.url.params["maxAgeInDays"] == "90"
    assert KEY not in str(req.url)
    assert len(out) == 1 and (out[0].type_id, out[0].value) == ("rastro.IPv4Address", "118.25.6.39")
    assert out[0].properties == {
        "abuse_confidence_score": 100,
        "abuse_total_reports": 12,
        "abuse_distinct_users": 4,
        "abuse_last_reported": "2018-12-20T20:55:14+00:00",
        "usage_type": "Data Center/Web Hosting/Transit",
        "isp": "Tencent Cloud",
        "domain": "tencent.com",
        "country_code": "CN",
        "is_tor": False,
        "is_whitelisted": False,
    }
    assert len(ctx.raws) == 1


@respx.mock
async def test_abuseipdb_ipv6_y_campos_ausentes() -> None:
    route = respx.get(ABUSE).respond(json={"data": {"abuseConfidenceScore": 0, "isTor": None}})
    out, _ = await go("core.abuseipdb.ip", "rastro.IPv6Address", "2001:DB8::1")
    assert route.calls.last.request.url.params["ipAddress"] == "2001:db8::1"
    assert out[0].properties == {"abuse_confidence_score": 0}


@respx.mock
@pytest.mark.parametrize(
    ("code", "texto"),
    [(401, "rechazada"), (403, "rechazada"), (422, "rechazó"), (429, "cuota"), (500, "500")],
)
async def test_abuseipdb_errores(code: int, texto: str) -> None:
    respx.get(ABUSE).respond(code, json={"errors": [{"detail": "x", "status": code}]})
    with pytest.raises(Exception, match=texto) as ei:
        await go("core.abuseipdb.ip", "rastro.IPv4Address", "192.0.2.1")
    assert KEY not in str(ei.value)


@respx.mock
async def test_abuseipdb_respuesta_sin_data() -> None:
    respx.get(ABUSE).respond(json={"nada": 1})
    with pytest.raises(Exception, match="inesperada"):
        await go("core.abuseipdb.ip", "rastro.IPv4Address", "192.0.2.1")


async def test_abuseipdb_ip_invalida() -> None:
    with pytest.raises(Exception, match="no es una IP"):
        await go("core.abuseipdb.ip", "rastro.IPv4Address", "no-ip")


# ---------------------------------------------------------------- la clave no se filtra


@respx.mock
async def test_la_clave_no_aparece_en_logs_ni_propiedades() -> None:
    # Una fuente mal portada podría devolver la clave en su cuerpo; aun así, nada la copia.
    respx.get(ABUSE).respond(json=ABUSE_OK)
    respx.get(f"{VT}/ip_addresses/192.0.2.1").respond(404, json=ERR_BODY)
    respx.get(f"{VT}/domains/ejemplo.com").respond(
        json=vt_obj(
            last_analysis_stats=STATS, last_dns_records=[{"type": "A", "value": "192.0.2.5"}]
        )
    )
    runs = [
        await go("core.abuseipdb.ip", "rastro.IPv4Address", "118.25.6.39"),
        await go("core.virustotal.ip", "rastro.IPv4Address", "192.0.2.1"),
        await go("core.virustotal.domain", "rastro.Domain", "ejemplo.com"),
    ]
    for out, ctx in runs:
        blob = json.dumps(
            [[e.type_id, e.value, e.properties, e.link_label] for e in out] + [ctx.logs, ctx.raws],
            default=str,
        )
        assert KEY not in blob
