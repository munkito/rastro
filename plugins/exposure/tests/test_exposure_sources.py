"""Censys, SecurityTrails, Netlas y Criminal IP con respuestas grabadas."""

import httpx
import respx
from exposure_tests_helpers import KEY, dump, pairs, props, run_raw

CENSYS = "https://api.platform.censys.io/v3/global/asset/host/203.0.113.10"
ST = "https://api.securitytrails.com/v1"
NETLAS = "https://app.netlas.io/api/responses/"
CIP = "https://api.criminalip.io/v1/ip/data"
FP = "a" * 64


@respx.mock
async def test_censys_services_and_certificates() -> None:
    body = {
        "result": {
            "resource": {
                "services": [
                    {
                        "port": 443,
                        "protocol": "HTTP",
                        "transport_protocol": "TCP",
                        "cert": {
                            "fingerprint_sha256": FP.upper(),
                            "parsed": {"subject_dn": "CN=ejemplo.com", "issuer_dn": "CN=CA"},
                        },
                    },
                    {"port": 22, "protocol": "SSH", "cert": {"fingerprint_sha256": "corto"}},
                    {"port": True},
                ]
            }
        }
    }
    route = respx.get(CENSYS).mock(return_value=httpx.Response(200, json=body))
    out, ctx = await run_raw("exposure.censys.host", "rastro.IPv4Address", "203.0.113.10")
    assert route.calls.last.request.headers["authorization"] == f"Bearer {KEY}"
    assert ("rastro.Port", "443") in pairs(out) and ("rastro.Service", "http") in pairs(out)
    assert props(out, "rastro.Certificate", FP)["subject"] == "CN=ejemplo.com"
    assert sum(t == "rastro.Certificate" for t, _ in pairs(out)) == 1
    assert KEY not in dump(out, ctx)


@respx.mock
async def test_securitytrails_subdomains_and_history() -> None:
    sub = respx.get(f"{ST}/domain/ejemplo.com/subdomains").mock(
        return_value=httpx.Response(
            200, json={"subdomains": ["www", "api", "bad name", "x/y", "www", 7, "A.B"]}
        )
    )
    out, ctx = await run_raw("exposure.securitytrails.subdomains", "rastro.Domain", "Ejemplo.COM")
    assert sub.calls.last.request.headers["apikey"] == KEY
    assert pairs(out) == [
        ("rastro.DNSName", "www.ejemplo.com"),
        ("rastro.DNSName", "api.ejemplo.com"),
        ("rastro.DNSName", "a.b.ejemplo.com"),
    ]
    assert KEY not in dump(out, ctx)
    hist = {
        "records": [
            {
                "first_seen": "2020-01-02",
                "last_seen": "2021-03-04",
                "values": [{"ip": "203.0.113.5"}, {"ip": "no-ip"}, {"ip": "2001:db8::1"}],
            },
            "x",
        ]
    }
    respx.get(f"{ST}/history/ejemplo.com/dns/a").mock(return_value=httpx.Response(200, json=hist))
    out, _ = await run_raw("exposure.securitytrails.dns_history", "rastro.Domain", "ejemplo.com")
    assert [(e.value, e.link_label) for e in out] == [("203.0.113.5", "A 2020-01-02 → 2021-03-04")]


@respx.mock
async def test_securitytrails_caps_hostile_lists() -> None:
    names = [f"h{i}" for i in range(5000)]
    respx.get(f"{ST}/domain/ejemplo.com/subdomains").mock(
        return_value=httpx.Response(200, json={"subdomains": names})
    )
    out, _ = await run_raw("exposure.securitytrails.subdomains", "rastro.Domain", "ejemplo.com")
    assert len(out) == 50


@respx.mock
async def test_netlas_ip_and_domain_queries() -> None:
    body = {
        "items": [
            {"data": {"ip": "203.0.113.10", "port": 443, "protocol": "https", "prot4": "tcp"}},
            {"data": {"port": 53, "protocol": "dns", "prot4": "udp"}},
            {"data": {"port": "no"}},
            "x",
        ]
    }
    route = respx.get(NETLAS).mock(return_value=httpx.Response(200, json=body))
    out, ctx = await run_raw("exposure.netlas.host", "rastro.IPv4Address", "203.0.113.10")
    req = route.calls.last.request
    assert req.url.params["q"] == "ip:203.0.113.10"
    assert req.headers["authorization"] == f"Bearer {KEY}" and "key" not in req.url.params
    assert ("rastro.Service", "https") in pairs(out) and props(out, "rastro.Port", "53")[
        "protocol"
    ] == "udp"
    assert KEY not in dump(out, ctx)
    await run_raw("exposure.netlas.host", "rastro.Domain", "Ejemplo.com")
    assert route.calls.last.request.url.params["q"] == "host:ejemplo.com"


async def test_netlas_rejects_query_injection() -> None:
    import pytest

    with pytest.raises(Exception, match="no es un dominio"):
        await run_raw("exposure.netlas.host", "rastro.Domain", "a.com OR host:*")


@respx.mock
async def test_criminalip_score_tags_ports() -> None:
    body = {
        "score": {"inbound": "Critical", "outbound": "<script>"},
        "issues": {"is_vpn": True, "is_tor": False, "is_scanner": True, "other": True},
        "port": {"data": [{"open_port_no": 80, "socket": "tcp", "app_name": "Apache"}, "x"]},
    }
    route = respx.get(CIP).mock(return_value=httpx.Response(200, json=body))
    out, ctx = await run_raw("exposure.criminalip.ip", "rastro.IPv4Address", "203.0.113.10")
    assert route.calls.last.request.headers["x-api-key"] == KEY
    own = props(out, "rastro.IPv4Address", "203.0.113.10")
    assert own == {"criminalip_inbound": "critical", "criminalip_tags": ["scanner", "vpn"]}
    assert ("rastro.Port", "80") in pairs(out) and ("rastro.Service", "apache") in pairs(out)
    assert KEY not in dump(out, ctx)
