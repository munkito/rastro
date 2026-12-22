"""El stub de fuentes (scripts/e2e) contesta a los transforms de las machines de ejemplo.

Sin Docker ni red: el cliente httpx reescribe la URL como `RASTRO_SOURCE_STUB`
(`https://host/ruta?c` → `/host/ruta?c`) y la sirve la función `answer` del stub.
"""

import importlib.util
import ipaddress
import re
import sys
from pathlib import Path
from typing import Any

import httpx
from core_tests_helpers import spec

from rastro_sdk import InEntity
from rastro_sdk.testing import FakeContext

STUB_PATH = Path(__file__).resolve().parents[3] / "scripts" / "e2e" / "sources_stub.py"
_mod_spec = importlib.util.spec_from_file_location("sources_stub", STUB_PATH)
assert _mod_spec is not None and _mod_spec.loader is not None
stub = importlib.util.module_from_spec(_mod_spec)
sys.modules["sources_stub"] = stub
_mod_spec.loader.exec_module(stub)

DOC_NETS = [ipaddress.ip_network(n) for n in ("192.0.2.0/24", "198.51.100.0/24", "203.0.113.0/24")]
DOC_NETS.append(ipaddress.ip_network("2001:db8::/32"))
FAKE_KEY = "fake-test-virustotal"
BAD = "a" * 64
CLEAN = "b" * 64


def _handler(request: httpx.Request) -> httpx.Response:
    status, body = stub.answer(request.url.path, _query(request), dict(request.headers))
    return httpx.Response(status, json=body)


def _query(request: httpx.Request) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for key, value in request.url.params.multi_items():
        out.setdefault(key, []).append(value)
    return out


class _StubClient(httpx.AsyncClient):
    """Como `SafeClient` con `source_stub`: pone el host como primer tramo de la ruta."""

    async def get(self, url: Any, **kw: Any) -> httpx.Response:  # type: ignore[override]
        parsed = httpx.URL(str(url))
        return await super().get(
            f"http://stub/{parsed.netloc.decode()}{parsed.raw_path.decode()}", **kw
        )


async def call(
    tid: str, type_id: str, value: str, *, limit: int = 1000, key: str | None = None, **st: Any
) -> list[tuple[str, str, dict[str, Any]]]:
    s = spec(tid)
    async with _StubClient(transport=httpx.MockTransport(_handler)) as http:
        ctx = FakeContext(
            limit=limit, api_key=key, settings={**s.settings_defaults(), **st}, http=http
        )
        out = await s.func(InEntity(type_id, value, {}, "e1"), ctx)
    return [(r.type_id, r.value, dict(r.properties or {})) for r in out]


def values(rows: list[tuple[str, str, dict[str, Any]]], type_id: str) -> list[str]:
    return [v for t, v, _ in rows if t == type_id]


def test_unknown_routes_are_404() -> None:
    assert stub.answer("/otro.example/x", {})[0] == 404
    assert stub.answer("/crt.sh/", {"q": ["%.a.example"]})[0] == 200
    assert stub.answer("/internetdb.shodan.io/192.0.2.99", {})[0] == 404
    assert stub.answer("/data.iana.org/rdap/otro.json", {})[0] == 404
    assert stub.answer("/rdap.registro.example/domain/a.com", {})[0] == 404


def test_virustotal_requires_a_key() -> None:
    assert stub.answer(f"/www.virustotal.com/api/v3/files/{BAD}", {})[0] == 401
    ok = stub.answer(f"/www.virustotal.com/api/v3/files/{BAD}", {}, {"X-ApiKey": FAKE_KEY})
    assert ok[0] == 200
    miss = stub.answer("/www.virustotal.com/api/v3/files/" + "c" * 64, {}, {"x-apikey": FAKE_KEY})
    assert miss[0] == 404


def test_existing_routes_keep_their_answers() -> None:
    _, dns = stub.answer("/cloudflare-dns.com/dns-query", {"name": ["a.example"], "type": ["A"]})
    assert dns["Answer"][0]["data"] == "203.0.113.10"  # type: ignore[index]
    assert stub.answer("/cloudflare-dns.com/dns-query", {"name": ["nx-a"]})[1]["Status"] == 3  # type: ignore[index]
    _, rip = stub.answer("/stat.ripe.net/data/network-info/data.json", {})
    assert rip["data"]["prefix"] == "203.0.113.0/24"  # type: ignore[index]


async def test_crtsh_names_and_expired() -> None:
    every = await call("core.crtsh.domain_to_subdomains", "rastro.Domain", "empresa.example")
    names = set(values(every, "rastro.DNSName"))
    assert {"www.empresa.example", "dev.empresa.example", "vpn.empresa.example"} <= names
    assert "empresa.example" not in names
    live = await call(
        "core.crtsh.domain_to_subdomains", "rastro.Domain", "empresa.example", include_expired=False
    )
    gone = names - set(values(live, "rastro.DNSName"))
    assert gone == {"old.empresa.example", "admin-legacy.empresa.example"}


async def test_dns_resolves_documentation_addresses() -> None:
    ips = await call("core.dns.domain_to_ipv4", "rastro.DNSName", "www.empresa.example")
    assert values(ips, "rastro.IPv4Address") == ["203.0.113.10"]
    ptr = await call("core.dns.ip_to_dnsname", "rastro.IPv4Address", "203.0.113.10")
    assert values(ptr, "rastro.DNSName") == ["host.example"]


async def test_internetdb_ports_cves_and_names() -> None:
    rows = await call("core.internetdb.ip", "rastro.IPv4Address", "203.0.113.10")
    assert values(rows, "rastro.Port") == ["22", "80", "443", "3389"]
    assert values(rows, "rastro.CVE") == ["CVE-2099-0001", "CVE-2099-0002"]
    assert values(rows, "rastro.DNSName") == ["app.example", "www.example"]
    assert await call("core.internetdb.ip", "rastro.IPv4Address", "192.0.2.99") == []


async def test_rdap_domain_through_bootstrap() -> None:
    rows = await call("core.rdap.domain", "rastro.Domain", "empresa.example")
    assert "Registrador Ejemplo SL" in values(rows, "rastro.Organization")
    assert "Empresa Ejemplo SA" in values(rows, "rastro.Organization")
    assert values(rows, "rastro.EmailAddress") == ["contacto@empresa.example"]
    assert values(rows, "rastro.NSRecord") == ["ns1.example.net", "ns2.example.net"]


async def test_rdap_ip_ipv4_and_ipv6() -> None:
    for ip in ("203.0.113.10", "198.51.100.7", "2001:db8::10"):
        rows = await call("core.rdap.ip", "rastro.IPv4Address", ip)
        assert values(rows, "rastro.Netblock") == ["203.0.113.0/24"]
        assert values(rows, "rastro.EmailAddress") == ["abuse@red.example"]


async def test_ripestat_as_and_netblocks() -> None:
    rows = await call("core.ripestat.ip_to_as", "rastro.IPv4Address", "203.0.113.10")
    assert values(rows, "rastro.AS") == ["AS64500"]
    nets = await call("core.ripestat.as_to_netblocks", "rastro.AS", "AS64500")
    assert values(nets, "rastro.Netblock") == ["203.0.113.0/24", "198.51.100.0/24"]


async def test_nvd_scores() -> None:
    high = await call("core.nvd.cve", "rastro.CVE", "CVE-2099-0001")
    assert high[0][2]["cvss_score"] == 9.8
    low = await call("core.nvd.cve", "rastro.CVE", "CVE-2099-0002")
    assert low[0][2]["cvss_score"] == 5.3
    assert await call("core.nvd.cve", "rastro.CVE", "CVE-2099-9999") == []


async def test_virustotal_hash_detections() -> None:
    bad = await call("core.virustotal.hash", "rastro.SHA256Hash", BAD, key=FAKE_KEY)
    assert bad[0][2]["vt_malicious"] == 58
    clean = await call("core.virustotal.hash", "rastro.SHA256Hash", CLEAN, key=FAKE_KEY)
    assert clean[0][2]["vt_malicious"] == 0
    assert await call("core.virustotal.hash", "rastro.SHA256Hash", "c" * 64, key=FAKE_KEY) == []


def test_only_documentation_ranges_and_example_domains() -> None:
    """Ninguna IP real ni dominio real en los datos del stub."""
    text = "\n".join(
        p.read_text(encoding="utf-8") for p in (STUB_PATH.parent / "stub_data").iterdir()
    )
    for ip in set(re.findall(r"\b\d{1,3}(?:\.\d{1,3}){3}\b", text)):
        # Los nombres de consulta DNS inversa (Team Cymru) llevan la IP con los octetos al revés.
        rev = ".".join(reversed(ip.split(".")))
        assert any(ipaddress.ip_address(a) in n for a in (ip, rev) for n in DOC_NETS), ip
    for host in set(re.findall(r"[a-z0-9.-]+\.(?:com|org|net|es|io)\b", text)):
        cymru = re.fullmatch(r"((?:\d{1,3}\.){3}\d{1,3})\.origin\.asn\.cymru\.com", host)
        assert (
            # Hosts de las fuentes y espacios de nombres XML: no son objetivos.
            host
            in {
                "data.iana.org",
                "api.first.org",
                "check.torproject.org",
                "scsanctions.un.org",
                "www.boe.es",
                "www.w3.org",
            }
            or re.fullmatch(r"(?:[a-z0-9-]+\.)*example\.(?:com|org|net)", host)
            or re.fullmatch(
                r"(?:as)?(?:6449[6-9]|6450[01])\.asn\.cymru\.com", host
            )  # AS de documentación
            or (
                cymru
                and any(
                    ipaddress.ip_address(".".join(reversed(cymru[1].split(".")))) in n
                    for n in DOC_NETS
                )
            )
        ), host
