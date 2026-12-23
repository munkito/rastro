"""Paquete `exposure_cn` (FOFA y ZoomEye): contrato, avisos y respuestas grabadas."""

import base64
import json

import httpx
import pytest
import respx
from exposure_cn_tests_helpers import KEY, PKG, dump, pairs, props, run_raw, spec

from rastro_sdk.errors import QuotaExhausted
from rastro_sdk.loader import load_manifest
from rastro_sdk.verify import verify_package

FOFA = "https://fofa.info/api/v1/search/all"
ZE = "https://api.zoomeye.ai/v2/search"


def test_contract_and_china_warning() -> None:
    report = verify_package(PKG, [PKG.parent / "core"])
    assert report.ok, report.problems
    pkg = load_manifest(PKG)
    assert pkg.manifest["enabled_by_default"] is False
    text = pkg.manifest["disclaimer"]
    assert "jurisdicción china" in text and "República Popular China" in text
    assert "licencias" in text
    for src in pkg.manifest["sources"]:
        assert src["key_url"] and src["key_check"] and "china" in src["license"].lower()
    for tid in ("exposure_cn.fofa.host", "exposure_cn.zoomeye.host"):
        s = spec(tid)
        assert s.active is False and s.requires_api_key == s.source_id
        assert "JURISDICCIÓN CHINA" in (s.disclaimer or "")


@respx.mock
async def test_fofa_ip_domain_and_key_hidden() -> None:
    body = {
        "error": False,
        "results": [
            ["203.0.113.10", "443", "https", "x.com"],
            ["203.0.113.10", "22", "ssh", ""],
            ["x"],
            5,
        ],
    }
    route = respx.get(FOFA).mock(return_value=httpx.Response(200, json=body))
    out, ctx = await run_raw("exposure_cn.fofa.host", "rastro.IPv4Address", "203.0.113.10")
    params = route.calls.last.request.url.params
    assert params["key"] == KEY and "email" not in params
    assert base64.b64decode(params["qbase64"]) == b'ip="203.0.113.10"'
    assert ("rastro.Port", "443") in pairs(out) and ("rastro.Service", "ssh") in pairs(out)
    assert props(out, "rastro.Port", "22")["protocol"] == "tcp"
    assert KEY not in dump(out, ctx) and "key=" not in ctx.raws[0][1]
    await run_raw("exposure_cn.fofa.host", "rastro.Domain", "Ejemplo.com")
    assert (
        base64.b64decode(route.calls.last.request.url.params["qbase64"]) == b'domain="ejemplo.com"'
    )


@respx.mock
async def test_fofa_email_colon_key_is_sent_but_not_recorded() -> None:
    route = respx.get(FOFA).mock(
        return_value=httpx.Response(200, json={"error": False, "results": []})
    )
    out, ctx = await run_raw(
        "exposure_cn.fofa.host",
        "rastro.IPv4Address",
        "203.0.113.10",
        key="ana@ejemplo.com:test-key-123",
    )
    assert route.calls.last.request.url.params["email"] == "ana@ejemplo.com"
    assert "ana@ejemplo.com" not in dump(out, ctx) and KEY not in dump(out, ctx)


@respx.mock
async def test_fofa_json_errors_never_echo_source_text() -> None:
    route = respx.get(FOFA)
    route.mock(
        return_value=httpx.Response(200, json={"error": True, "errmsg": f"401 Unauthorized {KEY}"})
    )
    with pytest.raises(Exception, match="rechazada") as exc:
        await run_raw("exposure_cn.fofa.host", "rastro.IPv4Address", "203.0.113.10")
    assert KEY not in str(exc.value)
    route.mock(return_value=httpx.Response(200, json={"error": True, "errmsg": "[820031] limit"}))
    with pytest.raises(QuotaExhausted):
        await run_raw("exposure_cn.fofa.host", "rastro.IPv4Address", "203.0.113.10")
    route.mock(return_value=httpx.Response(200, json={"error": True, "errmsg": f"raro {KEY}"}))
    with pytest.raises(Exception, match="error") as exc:
        await run_raw("exposure_cn.fofa.host", "rastro.IPv4Address", "203.0.113.10")
    assert KEY not in str(exc.value)
    route.mock(return_value=httpx.Response(200, json={"error": False, "results": "x"}))
    assert (await run_raw("exposure_cn.fofa.host", "rastro.IPv4Address", "203.0.113.10"))[0] == []


@respx.mock
async def test_zoomeye_search_body_and_results() -> None:
    body = {
        "code": 60000,
        "data": [
            {"ip": "203.0.113.10", "port": 443, "service": "https"},
            {"port": 8080, "service": "http-proxy"},
            {"port": 99999},
            "x",
        ],
    }
    route = respx.post(ZE).mock(return_value=httpx.Response(200, json=body))
    out, ctx = await run_raw("exposure_cn.zoomeye.host", "rastro.IPv4Address", "203.0.113.10")
    req = route.calls.last.request
    assert req.headers["api-key"] == KEY
    sent = json.loads(req.content)
    assert base64.b64decode(sent["qbase64"]) == b'ip="203.0.113.10"' and sent["pagesize"] == 50
    assert ("rastro.Port", "443") in pairs(out) and ("rastro.Service", "http-proxy") in pairs(out)
    assert KEY not in dump(out, ctx)


ERR = [
    ("exposure_cn.fofa.host", "fofa.info", "GET"),
    ("exposure_cn.zoomeye.host", "api.zoomeye.ai", "POST"),
]


@respx.mock
@pytest.mark.parametrize(("tid", "host", "_m"), ERR)
async def test_http_errors(tid: str, host: str, _m: str) -> None:
    route = respx.route(host=host)
    args = (tid, "rastro.IPv4Address", "203.0.113.10")
    route.mock(return_value=httpx.Response(403, text=KEY))
    with pytest.raises(Exception, match="rechazada") as exc:
        await run_raw(*args)
    assert KEY not in str(exc.value)
    route.mock(return_value=httpx.Response(429))
    with pytest.raises(QuotaExhausted):
        await run_raw(*args)
    route.mock(return_value=httpx.Response(404))
    assert (await run_raw(*args))[0] == []
    route.mock(return_value=httpx.Response(200, content=b"{roto"))
    with pytest.raises(Exception, match="JSON"):
        await run_raw(*args)
    if "zoomeye" in tid:
        route.mock(return_value=httpx.Response(200, json={"code": 40001, "message": KEY}))
        with pytest.raises(Exception, match="error") as exc2:
            await run_raw(*args)
        assert KEY not in str(exc2.value)
    with pytest.raises(Exception, match="falta la clave"):
        await run_raw(*args, key=None)
    with pytest.raises(Exception, match="no es"):
        await run_raw(tid, "rastro.Domain", "a b;c")
