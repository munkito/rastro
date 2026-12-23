"""Shodan con respuestas grabadas."""

import httpx
import pytest
import respx
from exposure_tests_helpers import KEY, dump, pairs, props, run_raw

from rastro_sdk.errors import QuotaExhausted

URL = "https://api.shodan.io/shodan/host/203.0.113.10"
HOST = {
    "ip_str": "203.0.113.10",
    "ports": [22, 443],
    "vulns": ["CVE-2021-44228", "no-es-cve"],
    "data": [
        {
            "port": 443,
            "transport": "tcp",
            "product": "nginx",
            "version": "1.25.3",
            "cpe": ["cpe:/a:nginx:nginx:1.25.3"],
            "data": "HTTP/1.1 200 OK\r\nSet-Cookie: sid=SECRETO\r\n" + "x" * 500,
            "vulns": {"CVE-2023-44487": {"cvss": 7.5}},
        },
        {"port": 53, "transport": "udp", "product": "dnsmasq"},
        {"port": "x"},
        {"port": 70000},
        "basura",
    ],
}


@respx.mock
async def test_host_ports_services_cves_and_key_not_leaked() -> None:
    route = respx.get(URL).mock(return_value=httpx.Response(200, json=HOST))
    out, ctx = await run_raw("exposure.shodan.host", "rastro.IPv4Address", "203.0.113.10")
    assert route.calls.last.request.url.params["key"] == KEY
    assert ("rastro.Port", "443") in pairs(out) and ("rastro.Port", "53") in pairs(out)
    assert ("rastro.Service", "nginx") in pairs(out)
    assert ("rastro.CVE", "CVE-2021-44228") in pairs(out)
    assert ("rastro.CVE", "CVE-2023-44487") in pairs(out)
    assert all(v != "no-es-cve" for _, v in pairs(out))
    port = props(out, "rastro.Port", "443")
    assert port["service"] == "nginx" and port["cpe"].startswith("cpe:")
    assert port["banner"] == "HTTP/1.1 200 OK" and len(port["banner"]) <= 120
    assert props(out, "rastro.Port", "53")["protocol"] == "udp"
    assert KEY not in dump(out, ctx)
    assert "key=" not in ctx.raws[0][1]


@respx.mock
async def test_ports_only_fallback() -> None:
    respx.get(URL).mock(return_value=httpx.Response(200, json={"ports": [22, 80]}))
    out, _ = await run_raw("exposure.shodan.host", "rastro.IPv4Address", "203.0.113.10")
    assert pairs(out) == [("rastro.Port", "22"), ("rastro.Port", "80")]


@respx.mock
@pytest.mark.parametrize("status", [401, 403])
async def test_rejected_key(status: int) -> None:
    respx.get(URL).mock(return_value=httpx.Response(status, json={"error": f"bad {KEY}"}))
    with pytest.raises(Exception, match="rechazada") as exc:
        await run_raw("exposure.shodan.host", "rastro.IPv4Address", "203.0.113.10")
    assert KEY not in str(exc.value)


@respx.mock
async def test_quota_404_malformed_and_hostile() -> None:
    respx.get(URL).mock(return_value=httpx.Response(429, headers={"retry-after": "30"}))
    with pytest.raises(QuotaExhausted):
        await run_raw("exposure.shodan.host", "rastro.IPv4Address", "203.0.113.10")
    respx.get(URL).mock(return_value=httpx.Response(404, json={"error": "No information"}))
    out, ctx = await run_raw("exposure.shodan.host", "rastro.IPv4Address", "203.0.113.10")
    assert out == [] and ctx.logs
    respx.get(URL).mock(return_value=httpx.Response(200, content=b"{no json"))
    with pytest.raises(Exception, match="JSON"):
        await run_raw("exposure.shodan.host", "rastro.IPv4Address", "203.0.113.10")
    big = {"data": [{"port": p, "vulns": {f"CVE-2020-{1000 + p}": {}}} for p in range(1, 5000)]}
    respx.get(URL).mock(return_value=httpx.Response(200, json=big))
    out, _ = await run_raw("exposure.shodan.host", "rastro.IPv4Address", "203.0.113.10")
    assert len(out) <= 50
    weird = {"data": {"port": 1}, "vulns": "x", "ports": {"a": 1}}
    respx.get(URL).mock(return_value=httpx.Response(200, json=weird))
    assert (await run_raw("exposure.shodan.host", "rastro.IPv4Address", "203.0.113.10"))[0] == []


async def test_missing_key_and_bad_input() -> None:
    with pytest.raises(Exception, match="falta la clave"):
        await run_raw("exposure.shodan.host", "rastro.IPv4Address", "203.0.113.10", key=None)
    with pytest.raises(Exception, match="no es una dirección IP"):
        await run_raw("exposure.shodan.host", "rastro.IPv4Address", "../etc")
