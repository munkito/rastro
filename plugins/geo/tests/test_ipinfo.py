"""Transform geo.ipinfo.ip con respuestas grabadas (sin red)."""

import json
from typing import Any

import httpx
import pytest
import respx
from geo_tests_helpers import PKG, spec

from rastro_sdk import InEntity
from rastro_sdk.errors import QuotaExhausted
from rastro_sdk.loader import load_manifest
from rastro_sdk.testing import FakeContext

TID = "geo.ipinfo.ip"
URL = "https://api.ipinfo.io/lite/8.8.8.8"
KEY = "test-key-123"
BODY = {
    "ip": "8.8.8.8",
    "asn": "AS15169",
    "as_name": "Google LLC",
    "as_domain": "google.com",
    "country_code": "US",
    "country": "United States",
    "continent_code": "NA",
    "continent": "North America",
}


async def run(
    value: str = "8.8.8.8", type_id: str = "rastro.IPv4Address", *, key: str | None = KEY
) -> tuple[list[Any], FakeContext]:
    s = spec(TID)
    async with httpx.AsyncClient() as http:
        ctx = FakeContext(limit=12, settings=s.settings_defaults(), api_key=key, http=http)
        out = await s.func(InEntity(type_id, value, {}, "e1"), ctx)
    return list(out), ctx


@respx.mock
async def test_exito_ip_pais_y_as() -> None:
    route = respx.get(URL).mock(return_value=httpx.Response(200, json=BODY))
    out, ctx = await run()
    by = {e.type_id: e for e in out}
    assert by["rastro.IPv4Address"].properties["country_code"] == "US"
    assert by["rastro.IPv4Address"].properties["continent"] == "North America"
    assert (by["rastro.Country"].value, by["rastro.Country"].properties["iso_code"]) == (
        "United States",
        "US",
    )
    assert by["rastro.AS"].value == "AS15169" and by["rastro.AS"].properties["name"] == "Google LLC"
    assert route.calls.last.request.url.params["token"] == KEY
    assert ctx.raws and all("token" not in u and KEY not in u for _, u in ctx.raws)
    assert KEY not in json.dumps([vars(e) for e in out], default=str) + str(ctx.logs)


@respx.mock
async def test_ipv6() -> None:
    respx.get("https://api.ipinfo.io/lite/2001:4860:4860::8888").mock(
        return_value=httpx.Response(200, json=BODY)
    )
    out, _ = await run("2001:4860:4860::8888", "rastro.IPv6Address")
    assert out[0].type_id == "rastro.IPv6Address"


@respx.mock
@pytest.mark.parametrize("status", [401, 403])
async def test_clave_rechazada(status: int) -> None:
    respx.get(URL).mock(return_value=httpx.Response(status, text=f"token {KEY} malo"))
    with pytest.raises(Exception, match="rechazada") as exc:
        await run()
    assert KEY not in str(exc.value)


@respx.mock
async def test_429_es_cuota() -> None:
    respx.get(URL).mock(return_value=httpx.Response(429))
    with pytest.raises(QuotaExhausted):
        await run()


@respx.mock
async def test_404_sin_datos() -> None:
    respx.get(URL).mock(return_value=httpx.Response(404, json={"error": "x"}))
    out, ctx = await run()
    assert out == [] and ctx.logs


@respx.mock
@pytest.mark.parametrize("body", [b"<html>", b"[]", b"", b"null"])
async def test_json_mal_formado(body: bytes) -> None:
    respx.get(URL).mock(return_value=httpx.Response(200, content=body))
    with pytest.raises(Exception, match="IPinfo"):
        await run()


@respx.mock
async def test_5xx_y_red() -> None:
    respx.get(URL).mock(return_value=httpx.Response(502))
    with pytest.raises(Exception, match="502"):
        await run()
    respx.get(URL).mock(side_effect=httpx.ConnectError(f"caída {KEY}"))
    with pytest.raises(Exception, match="contactar") as exc:
        await run()
    assert KEY not in str(exc.value)


@respx.mock
async def test_campos_hostiles() -> None:
    hostile = {
        "asn": "AS1; DROP",
        "as_name": {"x": 1},
        "country_code": ["US"],
        "country": 5,
        "continent": "C" * 5000,
    }
    respx.get(URL).mock(return_value=httpx.Response(200, json=hostile))
    out, _ = await run()
    assert [e.type_id for e in out] == ["rastro.IPv4Address"]
    assert len(out[0].properties["continent"]) <= 120 and "country_code" not in out[0].properties


@respx.mock
async def test_respuesta_enorme() -> None:
    respx.get(URL).mock(return_value=httpx.Response(200, content=b"{" + b" " * 300_000 + b"}"))
    with pytest.raises(Exception, match="demasiado grande"):
        await run()


@pytest.mark.parametrize("bad", ["10.0.0.1", "127.0.0.1", "169.254.1.1", "no es ip", "", "::1"])
async def test_ip_no_publica_o_invalida_no_sale(bad: str) -> None:
    with respx.mock(assert_all_called=False) as mock:
        r = mock.route().mock(return_value=httpx.Response(200, json=BODY))
        with pytest.raises(Exception, match="IP"):
            await run(bad)
    assert r.call_count == 0


async def test_sin_clave_falla_sin_peticion() -> None:
    with pytest.raises(Exception, match="falta la clave"):
        await run(key=None)


def test_spec_y_manifiesto() -> None:
    s = spec(TID)
    assert s.active is False and s.requires_api_key == "ipinfo" and s.source_id == "ipinfo"
    assert s.disclaimer and not s.personal_data
    src = next(x for x in load_manifest(PKG).manifest["sources"] if x["id"] == "ipinfo")
    assert src["attribution_required"] and "IPinfo" in src["attribution"]
    assert src["key_check"]["auth"] == {"in": "query", "name": "token"}
