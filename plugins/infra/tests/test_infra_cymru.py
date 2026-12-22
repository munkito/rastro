"""Transforms de Team Cymru (TXT por DoH) con respuestas grabadas."""

import httpx
import pytest
import respx
from infra_tests_helpers import run, run_raw

DOH = "https://cloudflare-dns.com/dns-query"


def txt(*data: str, status: int = 0) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "Status": status,
            "Answer": [{"name": "x.", "type": 16, "TTL": 60, "data": d} for d in data],
        },
    )


@respx.mock
async def test_ipv4_a_as_con_prefijo_pais_registro_y_fecha() -> None:
    route = respx.get(DOH).mock(return_value=txt('"15169 | 8.8.8.0/24 | US | arin | 1992-12-01"'))
    out, ctx = await run_raw("infra.cymru.ip_to_as", "rastro.IPv4Address", "8.8.8.8")
    assert [(e.type_id, e.value, e.link_label) for e in out] == [
        ("rastro.AS", "AS15169", "originada por")
    ]
    assert out[0].properties == {
        "prefix": "8.8.8.0/24",
        "rir_country": "US",
        "registry": "arin",
        "allocated": "1992-12-01",
    }
    req = route.calls.last.request
    assert req.url.params["name"] == "8.8.8.8.origin.asn.cymru.com"
    assert req.url.params["type"] == "TXT" and len(ctx.raws) == 1


@respx.mock
async def test_ipv4_se_invierte() -> None:
    route = respx.get(DOH).mock(return_value=txt('"64496 | 192.0.2.0/24 | ZZ | ripencc | "'))
    await run("infra.cymru.ip_to_as", "rastro.IPv4Address", "192.0.2.77")
    assert route.calls.last.request.url.params["name"] == "77.2.0.192.origin.asn.cymru.com"


@respx.mock
async def test_ipv6_usa_origin6_con_nibbles() -> None:
    route = respx.get(DOH).mock(
        return_value=txt('"64496 | 2001:db8::/32 | ZZ | arin | 2001-01-01"')
    )
    out, _ = await run("infra.cymru.ip_to_as", "rastro.IPv6Address", "2001:db8::1")
    name = route.calls.last.request.url.params["name"]
    assert name.endswith(".origin6.asn.cymru.com") and name.startswith("1.0.0.0.")
    assert name.count(".") == 35  # 32 nibbles y origin6.asn.cymru.com
    assert out == [("rastro.AS", "AS64496", "originada por")]


@respx.mock
async def test_varios_as_en_una_respuesta_y_varios_registros() -> None:
    respx.get(DOH).mock(
        return_value=txt(
            '"64496 64497 | 192.0.2.0/24 | ZZ | arin | 2000-01-01"',
            '"64496 | 192.0.2.0/23 | ZZ | arin | 2000-01-01"',
        )
    )
    out, _ = await run("infra.cymru.ip_to_as", "rastro.IPv4Address", "192.0.2.1")
    assert [v for _, v, _ in out] == ["AS64496", "AS64497"]


@respx.mock
async def test_sin_origen_nxdomain_da_cero() -> None:
    respx.get(DOH).mock(return_value=txt(status=3))
    out, ctx = await run("infra.cymru.ip_to_as", "rastro.IPv4Address", "192.0.2.1")
    assert out == [] and any("no tiene origen" in m for _, m in ctx.logs)


@respx.mock
@pytest.mark.parametrize(
    "bad",
    [
        '"sin barras"',
        '"15169 | 8.8.8.0/24"',
        '"abc | 8.8.8.0/24 | US | arin | 1992-12-01"',
        '"15169 | no-es-red | US | arin | 1992-12-01"',
        '"15169 | 8.8.8.0/24 | USA | arin | 1992-12-01"',
        '"15169 | 8.8.8.0/24 | US | arin | ayer"',
        '""',
        '" | | | | "',
    ],
)
async def test_txt_mal_formado_da_error_claro(bad: str) -> None:
    respx.get(DOH).mock(return_value=txt(bad))
    with pytest.raises(Exception, match="Team Cymru devolvió un TXT mal formado"):
        await run("infra.cymru.ip_to_as", "rastro.IPv4Address", "192.0.2.1")


@respx.mock
async def test_as_info_nombre_pais_y_organizacion() -> None:
    route = respx.get(DOH).mock(return_value=txt('"15169 | US | arin | 2000-03-30 | GOOGLE, US"'))
    out, _ = await run_raw("infra.cymru.as_info", "rastro.AS", "as15169")
    assert route.calls.last.request.url.params["name"] == "AS15169.asn.cymru.com"
    assert (out[0].type_id, out[0].value) == ("rastro.AS", "AS15169")
    assert out[0].properties == {
        "as_name": "GOOGLE, US",
        "country": "US",
        "registry": "arin",
        "allocated": "2000-03-30",
    }
    assert (out[1].type_id, out[1].value, out[1].link_label) == (
        "rastro.Organization",
        "GOOGLE",
        "titular",
    )


@respx.mock
async def test_as_info_sin_datos_mal_formado_y_entrada_invalida() -> None:
    route = respx.get(DOH).mock(return_value=txt(status=3))
    out, _ = await run("infra.cymru.as_info", "rastro.AS", "AS64496")
    assert out == []
    respx.get(DOH).mock(return_value=txt('"15169 | US | arin | x | GOOGLE"'))
    with pytest.raises(Exception, match="mal formado"):
        await run("infra.cymru.as_info", "rastro.AS", "AS15169")
    route.reset()
    for bad in ("", "ASx", "AS12345678901", "15169; DROP"):
        with pytest.raises(Exception, match="no es un número de AS"):
            await run("infra.cymru.as_info", "rastro.AS", bad)
    assert route.call_count == 0


@respx.mock
async def test_servfail_y_ip_invalida() -> None:
    respx.get(DOH).mock(return_value=txt(status=2))
    with pytest.raises(Exception, match="SERVFAIL"):
        await run("infra.cymru.ip_to_as", "rastro.IPv4Address", "192.0.2.1")
    with pytest.raises(Exception, match="no es una IP"):
        await run("infra.cymru.ip_to_as", "rastro.IPv4Address", "999.1.1.1")
