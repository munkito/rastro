"""RDAP, crt.sh, InternetDB y RIPEstat con respuestas grabadas."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import httpx
import pytest
import respx

if TYPE_CHECKING:
    from core_tests_helpers import Run

IANA = "https://data.iana.org/rdap/{}.json"
DNS_BOOT = {
    "services": [
        [["com", "net"], ["https://rdap.verisign.com/com/v1/"]],
        [["es"], ["https://rdap.nic.es/"]],
    ]
}
IPV4_BOOT = {
    "services": [
        [["192.0.0.0/8"], ["https://rdap.arin.net/registry/"]],
        [["192.0.2.0/24"], ["https://rdap.db.ripe.net/"]],
        [["10.0.0.0/8"], ["http://inseguro.example/"]],
    ]
}


def vcard(*props: tuple[str, str]) -> list[Any]:
    return ["vcard", [["version", {}, "text", "4.0"], *[[k, {}, "text", v] for k, v in props]]]


DOMAIN = {
    "ldhName": "EJEMPLO.COM",
    "entities": [
        {
            "roles": ["registrar"],
            "vcardArray": vcard(("fn", "Registrador SA")),
            "entities": [
                {
                    "roles": ["abuse"],
                    "vcardArray": vcard(("fn", ""), ("email", "Abuse@Reg.example")),
                }
            ],
        },
        {
            "roles": ["registrant"],
            "vcardArray": vcard(("fn", "REDACTED FOR PRIVACY"), ("org", "Ejemplo SL")),
        },
        {
            "roles": ["technical"],
            "vcardArray": vcard(
                ("kind", "individual"), ("fn", "Ana Ruiz"), ("email", "redacted@privacy.example")
            ),
        },
    ],
    "nameservers": [{"ldhName": "NS1.EJEMPLO.COM"}, {"ldhName": "ns2.ejemplo.com."}],
}


@respx.mock
async def test_rdap_dominio(run: Run) -> None:
    respx.get(IANA.format("dns")).mock(return_value=httpx.Response(200, json=DNS_BOOT))
    route = respx.get("https://rdap.verisign.com/com/v1/domain/ejemplo.com").mock(
        return_value=httpx.Response(200, json=DOMAIN)
    )
    out, ctx = await run("core.rdap.domain", "rastro.Domain", "Ejemplo.com.")
    assert route.called
    assert out == [
        ("rastro.Domain", "Ejemplo.com.", ""),
        ("rastro.Organization", "Registrador SA", "registrador"),
        ("rastro.EmailAddress", "abuse@reg.example", "abuse"),
        ("rastro.Organization", "Ejemplo SL", "registrant"),
        ("rastro.Person", "Ana Ruiz", "technical"),
        ("rastro.NSRecord", "ns1.ejemplo.com", "NS"),
        ("rastro.NSRecord", "ns2.ejemplo.com", "NS"),
    ]
    assert len(ctx.raws) == 2


@respx.mock
async def test_rdap_dominio_sin_registro_o_tld_desconocido(run: Run) -> None:
    respx.get(IANA.format("dns")).mock(return_value=httpx.Response(200, json=DNS_BOOT))
    respx.get("https://rdap.nic.es/domain/nada.es").mock(return_value=httpx.Response(404))
    assert (await run("core.rdap.domain", "rastro.Domain", "nada.es"))[0] == []
    with pytest.raises(Exception, match="ningún servidor"):
        await run("core.rdap.domain", "rastro.Domain", "ejemplo.zz")


@respx.mock
async def test_rdap_ip_elige_el_prefijo_mas_largo(run: Run) -> None:
    respx.get(IANA.format("ipv4")).mock(return_value=httpx.Response(200, json=IPV4_BOOT))
    respx.get("https://rdap.db.ripe.net/ip/192.0.2.9").mock(
        return_value=httpx.Response(
            200,
            json={
                "name": "EJEMPLO-NET",
                "country": "ES",
                "cidr0_cidrs": [{"v4prefix": "192.0.2.0", "length": 24}],
                "entities": [
                    {
                        "roles": ["abuse"],
                        "vcardArray": vcard(("fn", "Abuse"), ("email", "abuse@ejemplo.net")),
                    }
                ],
            },
        )
    )
    out, _ = await run("core.rdap.ip", "rastro.IPv4Address", "192.0.2.9")
    assert out[0] == ("rastro.Netblock", "192.0.2.0/24", "RDAP")
    assert ("rastro.EmailAddress", "abuse@ejemplo.net", "abuse") in out


@respx.mock
async def test_rdap_ip_rango_sin_cidr_y_servidor_no_https(run: Run) -> None:
    respx.get(IANA.format("ipv4")).mock(return_value=httpx.Response(200, json=IPV4_BOOT))
    respx.get("https://rdap.arin.net/registry/ip/192.5.0.1").mock(
        return_value=httpx.Response(
            200, json={"startAddress": "192.5.0.0", "endAddress": "192.5.1.255", "name": "X"}
        )
    )
    out, _ = await run("core.rdap.ip", "rastro.IPv4Address", "192.5.0.1")
    assert [v for _, v, _ in out] == ["192.5.0.0/23"]
    with pytest.raises(Exception, match="ningún servidor"):
        await run("core.rdap.ip", "rastro.IPv4Address", "10.1.1.1")


@respx.mock
async def test_crtsh_subdominios_sin_comodin_ni_ajenos(run: Run) -> None:
    route = respx.get("https://crt.sh/").mock(
        return_value=httpx.Response(
            200,
            json=[
                {"name_value": "*.ejemplo.com\nwww.ejemplo.com"},
                {"name_value": "WWW.ejemplo.com\napi.ejemplo.com"},
                {"name_value": "ejemplo.com\notro.example\nmalejemplo.com"},
                {"name_value": "correo.ejemplo.com"},
                "basura",
            ],
        )
    )
    out, _ = await run(
        "core.crtsh.domain_to_subdomains", "rastro.Domain", "ejemplo.com", include_expired=False
    )
    assert [v for _, v, _ in out] == ["www.ejemplo.com", "api.ejemplo.com", "correo.ejemplo.com"]
    params = route.calls.last.request.url.params
    assert params["q"] == "%.ejemplo.com" and params["exclude"] == "expired"


@respx.mock
async def test_crtsh_caido(run: Run) -> None:
    respx.get("https://crt.sh/").mock(return_value=httpx.Response(502))
    with pytest.raises(Exception, match="502"):
        await run("core.crtsh.domain_to_subdomains", "rastro.Domain", "ejemplo.com")


@respx.mock
async def test_internetdb(run: Run) -> None:
    respx.get("https://internetdb.shodan.io/192.0.2.1").mock(
        return_value=httpx.Response(
            200,
            json={
                "ip": "192.0.2.1",
                "ports": [443, 80, 443],
                "vulns": ["cve-2024-3094"],
                "hostnames": ["www.ejemplo.com."],
                "cpes": [],
                "tags": [],
            },
        )
    )
    out, _ = await run("core.internetdb.ip", "rastro.IPv4Address", "192.0.2.1")
    assert out == [
        ("rastro.Port", "80", "abierto"),
        ("rastro.Port", "443", "abierto"),
        ("rastro.CVE", "CVE-2024-3094", "vulnerable"),
        ("rastro.DNSName", "www.ejemplo.com", "nombre"),
    ]
    respx.get("https://internetdb.shodan.io/192.0.2.2").mock(
        return_value=httpx.Response(404, json={"detail": "No information available"})
    )
    assert (await run("core.internetdb.ip", "rastro.IPv4Address", "192.0.2.2"))[0] == []


def ripe(data: dict[str, Any], status: str = "supported - connecting to ursa") -> dict[str, Any]:
    return {"status": "ok", "data_call_status": status, "data": data}


@respx.mock
async def test_ripestat_ip_a_as(run: Run) -> None:
    info = respx.get("https://stat.ripe.net/data/network-info/data.json").mock(
        return_value=httpx.Response(200, json=ripe({"asns": ["64496"], "prefix": "192.0.2.0/24"}))
    )
    respx.get("https://stat.ripe.net/data/as-overview/data.json").mock(
        return_value=httpx.Response(200, json=ripe({"holder": "EJEMPLO-AS"}, "deprecated"))
    )
    out, ctx = await run("core.ripestat.ip_to_as", "rastro.IPv4Address", "192.0.2.1")
    assert out == [
        ("rastro.AS", "AS64496", "anunciada por"),
        ("rastro.Netblock", "192.0.2.0/24", "prefijo"),
    ]
    assert info.calls.last.request.url.params["sourceapp"] == "rastro"
    assert any("deprecated" in m for lvl, m in ctx.logs if lvl == "warning")


@respx.mock
async def test_ripestat_as_a_prefijos_y_error(run: Run) -> None:
    respx.get("https://stat.ripe.net/data/announced-prefixes/data.json").mock(
        return_value=httpx.Response(
            200,
            json=ripe(
                {
                    "prefixes": [{"prefix": f"198.51.{i}.0/24"} for i in range(20)]
                    + [{"prefix": "198.51.0.0/24"}]
                }
            ),
        )
    )
    out, _ = await run("core.ripestat.as_to_netblocks", "rastro.AS", "as64496", limit=12)
    assert len(out) == 12 and out[0][1] == "198.51.0.0/24"
    with pytest.raises(Exception, match="no es un número de AS"):
        await run("core.ripestat.as_to_netblocks", "rastro.AS", "nada")
    respx.get("https://stat.ripe.net/data/announced-prefixes/data.json").mock(
        return_value=httpx.Response(200, json={"status": "error", "messages": [["error", "x"]]})
    )
    with pytest.raises(Exception, match="RIPEstat"):
        await run("core.ripestat.as_to_netblocks", "rastro.AS", "AS1")
