"""Las respuestas de `scripts/e2e/stub_data/infra_*.json` hacen funcionar a cada transform."""

import ipaddress
import json
import re
from pathlib import Path
from typing import Any

import httpx
import respx
from infra_tests_helpers import PKG, run

DATA = PKG.parents[1] / "scripts" / "e2e" / "stub_data"
DOH = "https://cloudflare-dns.com/dns-query"
DOC_NETS = [ipaddress.ip_network(n) for n in ("192.0.2.0/24", "198.51.100.0/24", "203.0.113.0/24")]


def load(name: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((DATA / f"infra_{name}.json").read_text(encoding="utf-8"))
    return data


def test_solo_ips_de_documentacion() -> None:
    for path in DATA.glob("infra_*.json"):
        text = re.sub(r"\b[\d.]+\.origin\.asn\.cymru\.com", "", path.read_text(encoding="utf-8"))
        for ip in re.findall(r"\b\d{1,3}(?:\.\d{1,3}){3}\b", text):
            assert any(ipaddress.ip_address(ip) in net for net in DOC_NETS), (path.name, ip)


@respx.mock
async def test_mnemonic() -> None:
    qs = load("mnemonic")["queries"]
    for q, body in qs.items():
        respx.get(f"https://api.mnemonic.no/pdns/v3/{q}").mock(
            return_value=httpx.Response(200, json=body)
        )
    out, _ = await run("infra.mnemonic.dns_history", "rastro.Domain", "demo.example")
    assert {v for _, v, _ in out} == {"203.0.113.10", "198.51.100.7"}
    out, _ = await run("infra.mnemonic.ip_history", "rastro.IPv4Address", "203.0.113.10")
    assert [v for _, v, _ in out] == ["www.demo.example"]


@respx.mock
async def test_cymru() -> None:
    txt = load("cymru")["txt"]

    def side(request: httpx.Request) -> httpx.Response:
        data = txt.get(request.url.params["name"])
        answer = [{"type": 16, "data": data}] if data else []
        return httpx.Response(200, json={"Status": 0 if data else 3, "Answer": answer})

    respx.get(DOH).mock(side_effect=side)
    out, _ = await run("infra.cymru.ip_to_as", "rastro.IPv4Address", "203.0.113.10")
    assert out == [("rastro.AS", "AS64496", "originada por")]
    out, _ = await run("infra.cymru.as_info", "rastro.AS", "AS64496")
    assert ("rastro.Organization", "EXAMPLE-AS", "titular") in out


@respx.mock
async def test_peeringdb() -> None:
    respx.get("https://www.peeringdb.com/api/net").mock(
        return_value=httpx.Response(200, json=load("peeringdb")["nets"]["64496"])
    )
    out, _ = await run("infra.peeringdb.as_network", "rastro.AS", "AS64496")
    assert out[0][1] == "Example Networks SL" and len(out) == 3


@respx.mock
async def test_typosquat() -> None:
    registered = load("typosquat")["registered"]

    def side(request: httpx.Request) -> httpx.Response:
        ip = registered.get(request.url.params["name"])
        found = ip is not None and request.url.params["type"] == "A"
        answer = [{"type": 1, "data": ip}] if found else []
        return httpx.Response(200, json={"Status": 0 if found else 3, "Answer": answer})

    respx.get(DOH).mock(side_effect=side)
    out, _ = await run("infra.typosquat.domain", "rastro.Domain", "demo.example")
    assert out == [("rastro.Domain", "dmo.example", "parecido (omisión)")]


@respx.mock
async def test_leakix_y_greynoise() -> None:
    lx = load("leakix")
    respx.get("https://leakix.net/host/203.0.113.10").mock(
        return_value=httpx.Response(200, json=lx["hosts"]["203.0.113.10"])
    )
    respx.get("https://leakix.net/domain/demo.example").mock(
        return_value=httpx.Response(200, json=lx["domains"]["demo.example"])
    )
    grey = load("greynoise")["ips"]["198.51.100.7"]
    respx.get("https://api.greynoise.io/v3/community/198.51.100.7").mock(
        return_value=httpx.Response(200, json=grey)
    )
    out, _ = await run("infra.leakix.host", "rastro.IPv4Address", "203.0.113.10")
    assert [v for t, v, _ in out if t == "rastro.Port"] == ["22", "443"]
    out, _ = await run("infra.leakix.domain", "rastro.Domain", "demo.example")
    assert [v for _, v, _ in out] == ["443"]
    out, _ = await run("infra.greynoise.ip", "rastro.IPv4Address", "198.51.100.7")
    assert out == [("rastro.IPv4Address", "198.51.100.7", "")]


async def test_tor_lista_y_analizador(tmp_path: Path) -> None:
    from infra_tests_helpers import load_module

    parser = load_module("datasets/tor.py")
    f = tmp_path / "torbulkexitlist"
    f.write_text("\n".join(load("tor")["exit_ips"]) + "\n")
    keys = [r.key for r in parser.parse({"u": f}, {}, None)]
    out, _ = await run("infra.tor.ip_exit", "rastro.IPv4Address", "198.51.100.7", tor=keys)
    assert out == [("rastro.IPv4Address", "198.51.100.7", "")]
