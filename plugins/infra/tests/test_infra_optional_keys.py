"""Claves opcionales de GreyNoise, LeakIX, mnemonic y PeeringDB (F6b-2 E6)."""

import json

import httpx
import pytest
import respx
from infra_tests_helpers import PKG, run_raw, spec

from rastro_sdk.errors import QuotaExhausted
from rastro_sdk.loader import load_manifest

KEY = "test-key-123"
CASES = [
    # (transform, tipo, valor, URL, cabecera, valor de la cabecera, cuerpo)
    ("infra.greynoise.ip", "rastro.IPv4Address", "8.8.8.8",
     "https://api.greynoise.io/v3/community/8.8.8.8", "key", KEY, {"noise": False, "riot": True}),
    ("infra.leakix.host", "rastro.IPv4Address", "203.0.113.10",
     "https://leakix.net/host/203.0.113.10", "api-key", KEY, {"Services": [], "Leaks": []}),
    ("infra.mnemonic.dns_history", "rastro.DNSName", "example.com",
     "https://api.mnemonic.no/pdns/v3/example.com", "Argus-API-Key", KEY, {"data": []}),
    ("infra.peeringdb.as_network", "rastro.AS", "AS64500",
     "https://www.peeringdb.com/api/net", "Authorization", f"Api-Key {KEY}", {"data": []}),
]  # fmt: skip
IDS = [c[0] for c in CASES]


def _everything(out: list[object]) -> str:
    return json.dumps([vars(e) for e in out], default=str)


@pytest.mark.parametrize(("tid", "etype", "value", "url", "header", "sent", "body"), CASES, ids=IDS)
@respx.mock
async def test_con_clave_va_en_la_cabecera_y_nunca_en_la_url(
    tid: str, etype: str, value: str, url: str, header: str, sent: str, body: dict
) -> None:
    route = respx.get(url).mock(return_value=httpx.Response(200, json=body))
    out, ctx = await run_raw(tid, etype, value, api_key=KEY)
    req = route.calls.last.request
    assert req.headers[header] == sent
    assert KEY not in str(req.url)
    assert all(KEY not in raw_url for _, raw_url in ctx.raws)
    assert KEY not in _everything(out) and all(KEY not in m for _, m in ctx.logs)


@pytest.mark.parametrize(("tid", "etype", "value", "url", "header", "sent", "body"), CASES, ids=IDS)
@respx.mock
async def test_sin_clave_no_manda_cabecera_de_clave(
    tid: str, etype: str, value: str, url: str, header: str, sent: str, body: dict
) -> None:
    route = respx.get(url).mock(return_value=httpx.Response(200, json=body))
    await run_raw(tid, etype, value)
    assert header.lower() not in route.calls.last.request.headers


@pytest.mark.parametrize(("tid", "etype", "value", "url", "header", "sent", "body"), CASES, ids=IDS)
@pytest.mark.parametrize("status", [401, 403])
@respx.mock
async def test_clave_rechazada_da_mensaje_propio_sin_la_clave(
    tid: str, etype: str, value: str, url: str, header: str, sent: str, body: dict, status: int
) -> None:
    respx.get(url).mock(return_value=httpx.Response(status, text=f"bad key {KEY}"))
    with pytest.raises(Exception, match="rechazada") as exc:
        await run_raw(tid, etype, value, api_key=KEY)
    assert KEY not in str(exc.value)


@pytest.mark.parametrize(("tid", "etype", "value", "url", "header", "sent", "body"), CASES, ids=IDS)
@respx.mock
async def test_cuota_con_clave_sigue_siendo_source_quota(
    tid: str, etype: str, value: str, url: str, header: str, sent: str, body: dict
) -> None:
    respx.get(url).mock(return_value=httpx.Response(429, headers={"Retry-After": "7"}))
    with pytest.raises(QuotaExhausted):
        await run_raw(tid, etype, value, api_key=KEY)


@pytest.mark.parametrize("tid", IDS)
def test_las_specs_declaran_la_clave_opcional(tid: str) -> None:
    s = spec(tid)
    assert s.optional_api_key == s.source_id and not s.requires_api_key


def test_el_manifiesto_declara_key_url_y_key_check_https() -> None:
    sources = {s["id"]: s for s in load_manifest(PKG).manifest["sources"]}
    for sid in ("greynoise", "leakix", "mnemonic", "peeringdb"):
        s = sources[sid]
        assert s["auth"] == "api_key" and s["key_url"].startswith("https://")
        check = s["key_check"]
        assert check["url"].startswith("https://") and check["auth"]["in"] == "header"
        assert 404 not in check.get("ok", [200])
    assert sources["peeringdb"]["key_check"]["cost"] == "none"
    for sid in ("cymru", "tor", "typosquat"):
        assert "key_check" not in sources[sid] and sources[sid]["auth"] == "none"
