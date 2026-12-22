"""El stub de fuentes (scripts/e2e) contesta a las fuentes y descargas de los paquetes de F6b-1.

Sin Docker ni red. Cada ruta que `apps/web/e2e/f6b1.spec.ts` necesita responde, las descargas
de los conjuntos de datos las lee el analizador de su paquete y las IP y dominios son de
documentación.
"""

import ipaddress
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from test_stub_data import DOC_NETS, _handler, stub

from rastro_sdk import InEntity, TransformSpec
from rastro_sdk.datasets_spec import load_dataset_function
from rastro_sdk.loader import load_manifest
from rastro_sdk.testing import FakeContext
from rastro_sdk.transforms_loader import load_transforms

ROOT = Path(__file__).resolve().parents[3]
PLUGINS = ROOT / "plugins"
_SPECS: dict[str, TransformSpec] = {}


def _spec(tid: str) -> TransformSpec:
    pkg = tid.split(".")[0]
    if tid not in _SPECS:
        _SPECS.update({s.id: s for s in load_transforms(load_manifest(PLUGINS / pkg))})
    return _SPECS[tid]


class _Client(httpx.AsyncClient):
    async def get(self, url: Any, **kw: Any) -> httpx.Response:  # type: ignore[override]
        parsed = httpx.URL(str(url))
        return await super().get(
            f"http://stub/{parsed.netloc.decode()}{parsed.raw_path.decode()}", **kw
        )


async def call(tid: str, type_id: str, value: str, **settings: Any) -> list[Any]:
    s = _spec(tid)
    async with _Client(transport=httpx.MockTransport(_handler)) as http:
        ctx = FakeContext(limit=1000, settings={**s.settings_defaults(), **settings}, http=http)
        return list(await s.func(InEntity(type_id, value, {}, "e1"), ctx))


def _pairs(out: list[Any]) -> set[tuple[str, str]]:
    return {(r.type_id, r.value) for r in out}


async def test_cymru_ip_to_as_and_name() -> None:
    out = await call("infra.cymru.ip_to_as", "rastro.IPv4Address", "203.0.113.10")
    assert ("rastro.AS", "AS64496") in _pairs(out)
    out = await call("infra.cymru.as_info", "rastro.AS", "AS64496")
    assert any(r.properties and "EXAMPLE-AS" in str(r.properties) for r in out)


async def test_typosquat_only_registered_candidates_exist() -> None:
    out = await call("infra.typosquat.domain", "rastro.Domain", "demo.example")
    assert [r.value for r in out] == ["dmo.example"]


async def test_dns_for_other_names_is_unchanged() -> None:
    assert (
        stub.answer("/cloudflare-dns.com/dns-query", {"name": ["example.com"], "type": ["A"]})[1][
            "Answer"
        ][0]["data"]
        == "203.0.113.10"
    )
    assert stub.answer("/cloudflare-dns.com/dns-query", {"name": ["demo.example"], "type": ["A"]})[
        1
    ]["Answer"]


async def test_infra_sources() -> None:
    out = await call("infra.mnemonic.dns_history", "rastro.DNSName", "demo.example")
    assert ("rastro.IPv4Address", "203.0.113.10") in _pairs(out)
    out = await call("infra.peeringdb.as_network", "rastro.AS", "AS64496")
    assert out
    out = await call("infra.leakix.host", "rastro.IPv4Address", "203.0.113.10")
    assert out
    out = await call("infra.greynoise.ip", "rastro.IPv4Address", "198.51.100.7")
    assert out


async def test_mnemonic_quota_name_answers_402_with_wait() -> None:
    status, body = stub.answer("/api.mnemonic.no/pdns/v3/quota.example", {})
    assert status == 402 and body["metaData"]["millisUntilResourcesAvailable"] > 0
    with pytest.raises(Exception, match=r"(?i)cuota|quota|límite|402"):
        await call("infra.mnemonic.dns_history", "rastro.DNSName", "quota.example")


async def test_vulns_sources() -> None:
    out = await call("vulns.epss.cve", "rastro.CVE", "CVE-2099-0001")
    assert out
    assert not await call("vulns.epss.cve", "rastro.CVE", "CVE-2099-0002")
    assert await call("vulns.osv.cve", "rastro.CVE", "CVE-2099-0001")
    assert await call("vulns.hashlookup.hash", "rastro.MD5Hash", "d41d8cd98f00b204e9800998ecf8427e")


async def test_registries_sources() -> None:
    out = await call(
        "registries.gleif.organization", "rastro.Organization", "Ejemplo E2E Holding SL"
    )
    assert any(r.type_id == "rastro.LEI" or "5299000EJEMPLOE2E011" in str(r) for r in out)


async def test_crypto_geo_breaches_sources() -> None:
    addr = "1BvBMSEYstWetqTFn5Au4m4GFg7xJaNVN2"
    assert await call("crypto.btc.address", "rastro.CryptoWallet", addr)
    assert await call("geo.nominatim.address_to_location", "rastro.Address", "Calle Ejemplo 1")
    assert await call("breaches.xposedornot.email", "rastro.EmailAddress", "ana@example.example")


def _download(host_path: str, query: dict[str, list[str]] | None = None) -> bytes:
    status, body = stub.answer(host_path, query or {})
    assert status == 200, host_path
    return body.encode() if isinstance(body, str) else __import__("json").dumps(body).encode()


def _parse(pkg: str, name: str, raw: bytes, tmp: Path) -> list[Any]:
    path = tmp / f"{pkg}-{name}"
    path.write_bytes(raw)
    parse = load_dataset_function(load_manifest(PLUGINS / pkg), f"datasets/{name}.py:parse")
    return list(parse({"u": path}, {}, None))


def test_dataset_downloads_parse(tmp_path: Path) -> None:
    tor = _parse("infra", "tor", _download("/check.torproject.org/torbulkexitlist"), tmp_path)
    assert {r.key for r in tor} == {"198.51.100.7", "203.0.113.200"}
    kev = _parse(
        "vulns",
        "kev",
        _download("/www.cisa.gov/sites/default/files/feeds/known_exploited_vulnerabilities.json"),
        tmp_path,
    )
    assert "CVE-2099-0001" in {r.key for r in kev}
    sec = _parse(
        "registries", "sec_tickers", _download("/www.sec.gov/files/company_tickers.json"), tmp_path
    )
    assert sec
    eu = "/webgate.ec.europa.eu/fsd/fsf/public/files/xmlFullSanctionsList_1_1/content"
    assert _parse("sanctions", "eu_fsf", _download(eu, {"token": ["x"]}), tmp_path)
    ofac = "/sanctionslistservice.ofac.treasury.gov/api/PublicationPreview/exports/"
    assert _parse("sanctions", "ofac", _download(ofac + "SDN.XML"), tmp_path)
    assert _parse("sanctions", "ofac", _download(ofac + "CONSOLIDATED.XML"), tmp_path)
    un = _download("/scsanctions.un.org/resources/xml/en/consolidated.xml")
    assert _parse("sanctions", "un_sc", un, tmp_path)


def test_borme_summary_and_xml_for_today_only(tmp_path: Path) -> None:
    today = datetime.now(UTC).strftime("%Y%m%d")
    base = "/www.boe.es/datosabiertos/api/borme/sumario/"
    urls = load_dataset_function(
        load_manifest(PLUGINS / "registries"), "datasets/borme_urls.py:section_a_urls"
    )
    found = urls(_download(base + today))
    assert found == ["https://www.boe.es/diario_borme/xml.php?id=BORME-A-2026-250-28"]
    status, body = stub.answer(base + "20200101", {})
    assert status == 404 and urls(body.encode()) == []
    xml = _download("/www.boe.es/diario_borme/xml.php", {"id": ["BORME-A-2026-250-28"]})
    rows = _parse("registries", "borme_acts", xml, tmp_path)
    assert any("EJEMPLO E2E HOLDING" in r.name.upper() for r in rows)


def test_stub_addresses_are_documentation_only() -> None:
    for raw in ("198.51.100.7", "203.0.113.10", "203.0.113.55", "203.0.113.200"):
        assert any(ipaddress.ip_address(raw) in n for n in DOC_NETS)


def test_unknown_f6b1_routes_are_404() -> None:
    assert stub.answer("/api.osv.dev/v1/vulns/CVE-2000-1", {})[0] == 404
    assert stub.answer("/leakix.net/host/192.0.2.99", {})[0] == 404
    assert stub.answer("/api.xposedornot.com/v1/check-email/otro@x.example", {})[0] == 404
    assert stub.answer("/mempool.space/api/address/1x", {})[0] == 404
