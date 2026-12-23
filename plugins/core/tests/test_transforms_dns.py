"""Transforms DNS (DoH JSON) con respuestas grabadas."""

from __future__ import annotations

from typing import TYPE_CHECKING

import httpx
import pytest
import respx

if TYPE_CHECKING:
    from core_tests_helpers import Run


DOH = "https://cloudflare-dns.com/dns-query"


def answer(rtype: int, *data: str, status: int = 0) -> dict[str, object]:
    return {
        "Status": status,
        "Answer": [{"name": "x.", "type": rtype, "TTL": 60, "data": d} for d in data],
    }


@respx.mock
async def test_a_solo_ipv4_validas_sin_repetir_y_con_procedencia(run: Run) -> None:
    route = respx.get(DOH).mock(
        return_value=httpx.Response(
            200,
            json={
                "Status": 0,
                "Answer": [
                    {"type": 5, "data": "alias.ejemplo.com."},
                    {"type": 1, "data": "192.0.2.1"},
                    {"type": 1, "data": "192.0.2.1"},
                    {"type": 1, "data": "no-es-ip"},
                    {"type": 1, "data": "198.51.100.7"},
                ],
            },
        )
    )
    out, ctx = await run("core.dns.domain_to_ipv4", "rastro.Domain", "ejemplo.com")
    assert out == [
        ("rastro.IPv4Address", "192.0.2.1", "A"),
        ("rastro.IPv4Address", "198.51.100.7", "A"),
    ]
    req = route.calls.last.request
    assert req.url.params["name"] == "ejemplo.com" and req.url.params["type"] == "A"
    assert req.headers["accept"] == "application/dns-json"
    assert len(ctx.raws) == 1 and len(ctx.raws[0][0]) == 64


@respx.mock
async def test_resolvedor_configurable_y_limite(run: Run) -> None:
    other = "https://dns.example/resolve"
    respx.get(other).mock(
        return_value=httpx.Response(200, json=answer(1, *(f"192.0.2.{i}" for i in range(1, 30))))
    )
    out, _ = await run(
        "core.dns.domain_to_ipv4", "rastro.DNSName", "a.ejemplo.com", limit=12, resolver=other
    )
    assert len(out) == 12


@respx.mock
async def test_nxdomain_vacio_y_servfail_error(run: Run) -> None:
    respx.get(DOH).mock(return_value=httpx.Response(200, json={"Status": 3}))
    out, ctx = await run("core.dns.domain_to_ipv4", "rastro.Domain", "noexiste.example")
    assert out == [] and any("NXDOMAIN" in m for _, m in ctx.logs)
    respx.get(DOH).mock(return_value=httpx.Response(200, json={"Status": 2}))
    with pytest.raises(Exception, match="SERVFAIL"):
        await run("core.dns.domain_to_ipv4", "rastro.Domain", "roto.example")
    respx.get(DOH).mock(return_value=httpx.Response(503))
    with pytest.raises(Exception, match="503"):
        await run("core.dns.domain_to_ipv4", "rastro.Domain", "roto.example")
    respx.get(DOH).mock(return_value=httpx.Response(200, text="<html>"))
    with pytest.raises(Exception, match="JSON"):
        await run("core.dns.domain_to_ipv4", "rastro.Domain", "roto.example")


@respx.mock
async def test_aaaa_normaliza(run: Run) -> None:
    respx.get(DOH).mock(
        return_value=httpx.Response(200, json=answer(28, "2001:DB8:0:0::1", "192.0.2.1"))
    )
    out, _ = await run("core.dns.domain_to_ipv6", "rastro.Domain", "ejemplo.com")
    assert out == [("rastro.IPv6Address", "2001:db8::1", "AAAA")]


@respx.mock
async def test_mx_ordenado_por_prioridad_con_propiedad(run: Run) -> None:
    respx.get(DOH).mock(
        return_value=httpx.Response(
            200,
            json=answer(
                15, "20 MX2.Ejemplo.com.", "10 mx1.ejemplo.com.", "basura", "30 mx1.ejemplo.com."
            ),
        )
    )
    out, _ = await run("core.dns.domain_to_mx", "rastro.Domain", "ejemplo.com")
    assert out == [
        ("rastro.MXRecord", "mx1.ejemplo.com", "MX 10"),
        ("rastro.MXRecord", "mx2.ejemplo.com", "MX 20"),
    ]


@respx.mock
async def test_ns_cname_txt_soa(run: Run) -> None:
    respx.get(DOH, params={"type": "NS"}).mock(
        return_value=httpx.Response(200, json=answer(2, "ns2.ejemplo.com.", "NS1.ejemplo.com."))
    )
    respx.get(DOH, params={"type": "CNAME"}).mock(
        return_value=httpx.Response(200, json=answer(5, "destino.cdn.example."))
    )
    respx.get(DOH, params={"type": "TXT", "name": "ejemplo.com"}).mock(
        return_value=httpx.Response(
            200, json=answer(16, '"v=spf1 " "include:_spf.example ~all"', '"a\\"b"')
        )
    )
    respx.get(DOH, params={"type": "TXT", "name": "_dmarc.ejemplo.com"}).mock(
        return_value=httpx.Response(200, json={"Status": 3})
    )
    respx.get(DOH, params={"type": "SOA"}).mock(
        return_value=httpx.Response(
            200,
            json=answer(
                6, "ns1.ejemplo.com. hostmaster.ejemplo.com. 2026121801 7200 3600 1209600 3600"
            ),
        )
    )
    ns, _ = await run("core.dns.domain_to_ns", "rastro.Domain", "ejemplo.com")
    assert [v for _, v, _ in ns] == ["ns1.ejemplo.com", "ns2.ejemplo.com"]
    cname, _ = await run("core.dns.dnsname_to_cname", "rastro.DNSName", "www.ejemplo.com")
    assert cname == [("rastro.DNSName", "destino.cdn.example", "CNAME")]
    txt, _ = await run("core.dns.domain_to_txt", "rastro.Domain", "ejemplo.com")
    assert [v for _, v, _ in txt] == ["v=spf1 include:_spf.example ~all", 'a"b']
    soa, _ = await run("core.dns.domain_to_soa", "rastro.Domain", "ejemplo.com")
    assert soa[0] == ("rastro.NSRecord", "ns1.ejemplo.com", "SOA primario")
    assert "2026121801" in soa[1][1]


@respx.mock
async def test_ptr_ipv4_e_ipv6(run: Run) -> None:
    route = respx.get(DOH).mock(
        return_value=httpx.Response(200, json=answer(12, "host.ejemplo.com."))
    )
    out, _ = await run("core.dns.ip_to_dnsname", "rastro.IPv4Address", "192.0.2.10")
    assert out == [("rastro.DNSName", "host.ejemplo.com", "PTR")]
    assert route.calls.last.request.url.params["name"] == "10.2.0.192.in-addr.arpa"
    await run("core.dns.ip_to_dnsname", "rastro.IPv6Address", "2001:db8::1")
    assert route.calls.last.request.url.params["name"].endswith("8.b.d.0.1.0.0.2.ip6.arpa")
    with pytest.raises(Exception, match="no es una IP"):
        await run("core.dns.ip_to_dnsname", "rastro.IPv4Address", "nada")


@respx.mock
async def test_source_url_del_resolvedor_solo_lleva_esquema_y_host(run: Run) -> None:
    """F6: el resolvedor del admin puede llevar credenciales o un perfil privado."""
    private = "https://usuario:CLAVE-9f3c@8.8.8.8:8443/dns-query/PERFIL?token=TOKEN-SECRETO"
    respx.get(host="8.8.8.8").mock(return_value=httpx.Response(200, json=answer(1, "192.0.2.1")))
    out, ctx = await run(
        "core.dns.domain_to_ipv4", "rastro.DNSName", "a.ejemplo.com", resolver=private
    )
    assert out and {url for _, url in ctx.raws} == {"https://8.8.8.8:8443"}


@respx.mock
async def test_txt_en_blanco_se_omite_y_el_largo_se_recorta(run: Run) -> None:
    """F2 del escaneo del 23/12/2026: un TXT en blanco o de más de 2.048 caracteres no puede
    tumbar el job entero (el grafo los rechaza y el alta es todo o nada)."""
    long = "v=spf1 " + "a" * 2100
    respx.get(DOH, params={"type": "TXT", "name": "ejemplo.com"}).mock(
        return_value=httpx.Response(200, json=answer(16, '" "', f'"{long}"', '"v=spf1 -all"'))
    )
    respx.get(DOH, params={"type": "TXT", "name": "_dmarc.ejemplo.com"}).mock(
        return_value=httpx.Response(200, json=answer(16, '"   "', '"v=DMARC1; p=none"'))
    )
    txt, _ = await run("core.dns.domain_to_txt", "rastro.Domain", "ejemplo.com")
    values = [v for _, v, _ in txt]
    assert values == [long[:2048], "v=spf1 -all", "v=DMARC1; p=none"]
    assert all(v.strip() and len(v) <= 2048 for v in values)
