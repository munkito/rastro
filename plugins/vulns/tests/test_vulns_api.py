"""EPSS, OSV y hashlookup con respuestas grabadas (respx), sin red."""

import pytest
import respx
from vulns_tests_helpers import execute, expect_source_error, spec, stub

from rastro_sdk.errors import QuotaExhausted

EPSS = "https://api.first.org/data/v1/epss"
OSV = "https://api.osv.dev/v1/vulns/"
HL = "https://hashlookup.circl.lu/lookup/"
SHA256 = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
MD5 = "d41d8cd98f00b204e9800998ecf8427e"


# ---- EPSS
@respx.mock
async def test_epss_found_normalizes_id() -> None:
    route = respx.get(EPSS, params={"cve": "CVE-2099-0001"}).respond(json=stub("epss")["found"])
    out, ctx = await execute("vulns.epss.cve", "rastro.CVE", "  cve-2099-0001 ")
    assert route.call_count == 1 and ctx.raws
    p = out[0].properties
    assert p == {"epss": 0.94321, "epss_percentile": 0.99876, "epss_date": "2099-01-02"}


@respx.mock
async def test_epss_without_data_is_zero_results() -> None:
    respx.get(EPSS).respond(json=stub("epss")["empty"])
    out, _ = await execute("vulns.epss.cve", "rastro.CVE", "CVE-2099-0001")
    assert out == []


@respx.mock
async def test_epss_garbage_values_dropped() -> None:
    body = {"data": [{"cve": "CVE-2099-0001", "epss": "9", "percentile": "x", "date": "d"}]}
    respx.get(EPSS).respond(json=body)
    out, _ = await execute("vulns.epss.cve", "rastro.CVE", "CVE-2099-0001")
    assert out == []


@respx.mock
async def test_epss_unexpected_shape_and_bad_json() -> None:
    respx.get(EPSS).respond(json={"data": "x"})
    await expect_source_error("vulns.epss.cve", "rastro.CVE", "CVE-2099-0001", "inesperada")
    respx.get(EPSS).respond(content=b"<html>")
    await expect_source_error("vulns.epss.cve", "rastro.CVE", "CVE-2099-0001", "JSON válido")


@respx.mock
@pytest.mark.parametrize("value", ["CVE-1", "CVE-2099-0001\nCVE-2099-0002", "", "GHSA-1234"])
async def test_not_cve_fails_without_request(value: str) -> None:
    route = respx.get(url__regex=r".*").respond(json={})
    for tid in ("vulns.epss.cve", "vulns.osv.cve"):
        await expect_source_error(tid, "rastro.CVE", value, "no es un identificador CVE")
    assert route.call_count == 0


@respx.mock
async def test_quota_429_with_retry_after() -> None:
    respx.get(EPSS).respond(429, headers={"Retry-After": "120"})
    with pytest.raises(QuotaExhausted) as e:
        await execute("vulns.epss.cve", "rastro.CVE", "CVE-2099-0001")
    assert e.value.source == "vulns.epss" and e.value.retry_after == 120


@respx.mock
async def test_quota_429_without_header_and_500() -> None:
    respx.get(OSV + "CVE-2099-0001").respond(429)
    with pytest.raises(QuotaExhausted) as e:
        await execute("vulns.osv.cve", "rastro.CVE", "CVE-2099-0001")
    assert e.value.retry_after is None
    respx.get(OSV + "CVE-2099-0002").respond(500)
    await expect_source_error("vulns.osv.cve", "rastro.CVE", "CVE-2099-0002", "respondió 500")


# ---- OSV
@respx.mock
async def test_osv_packages_ranges_and_license() -> None:
    respx.get(OSV + "CVE-2099-0001").respond(json=stub("osv")["found"])
    out, _ = await execute("vulns.osv.cve", "rastro.CVE", "cve-2099-0001")
    assert [e.value for e in out] == ["PyPI:example-lib", "npm:example-lib"]
    py = out[0]
    assert py.type_id == "rastro.Package" and py.properties["osv_id"] == "GHSA-xxxx-xxxx-xxxx"
    assert py.properties["ranges"] == ["ECOSYSTEM: desde 0 hasta 1.2.3"]
    assert out[1].properties["ranges"] == ["SEMVER: desde 1.0.0 hasta <=1.4.0"]
    assert "CC-BY-4.0" in py.note and py.link_properties["license"] == "CC-BY-4.0"


@respx.mock
async def test_osv_404_and_no_packages_zero_results_with_warning() -> None:
    respx.get(OSV + "CVE-2099-0001").respond(404)
    out, ctx = await execute("vulns.osv.cve", "rastro.CVE", "CVE-2099-0001")
    assert out == [] and ctx.logs[-1][0] == "warning"
    respx.get(OSV + "CVE-2099-0003").respond(json=stub("osv")["no_packages"])
    out, ctx = await execute("vulns.osv.cve", "rastro.CVE", "CVE-2099-0003")
    assert out == [] and ctx.logs[-1][0] == "warning"


@respx.mock
async def test_osv_200_packages_capped_with_warning() -> None:
    affected = [{"package": {"ecosystem": "PyPI", "name": f"p{i}"}} for i in range(200)]
    respx.get(OSV + "CVE-2099-0001").respond(json={"id": "PYSEC-1", "affected": affected})
    out, ctx = await execute("vulns.osv.cve", "rastro.CVE", "CVE-2099-0001", limit=500)
    assert len(out) == 100
    assert any(level == "warning" and "200" in m for level, m in ctx.logs)


@respx.mock
async def test_osv_ranges_capped_and_unknown_license() -> None:
    rng = [{"type": "SEMVER", "events": [{"introduced": str(i)}]} for i in range(50)]
    body = {
        "id": "ZZZ-1",
        "affected": [{"package": {"ecosystem": "npm", "name": "a"}, "ranges": rng}],
    }
    respx.get(OSV + "CVE-2099-0001").respond(json=body)
    out, _ = await execute("vulns.osv.cve", "rastro.CVE", "CVE-2099-0001")
    assert len(out[0].properties["ranges"]) == 20
    assert out[0].link_properties["license"] == "sin verificar"


@respx.mock
@pytest.mark.parametrize(
    ("osv_id", "lic"),
    [
        ("RUSTSEC-2021-1", "CC0-1.0"),
        ("UBUNTU-CVE-2021-1", "CC-BY-SA-4.0"),
        ("CGA-aaaa", "CC-BY-NC-ND-4.0"),
        ("GHSA-a", "CC-BY-4.0"),
        ("nuevo-1", "sin verificar"),
    ],
)
async def test_osv_license_table(osv_id: str, lic: str) -> None:
    aff = [{"package": {"ecosystem": "npm", "name": "a"}}]
    respx.get(OSV + "CVE-2099-0001").respond(json={"id": osv_id, "affected": aff})
    out, _ = await execute("vulns.osv.cve", "rastro.CVE", "CVE-2099-0001")
    assert out[0].link_properties["license"] == lic and lic in out[0].note


# ---- hashlookup
@respx.mock
@pytest.mark.parametrize(
    ("type_id", "value", "kind"),
    [
        ("rastro.SHA256Hash", SHA256.upper(), "sha256"),
        ("rastro.MD5Hash", MD5, "md5"),
        ("rastro.SHA1Hash", "da39a3ee5e6b4b0d3255bfef95601890afd80709", "sha1"),
    ],
)
async def test_hashlookup_known(type_id: str, value: str, kind: str) -> None:
    route = respx.get(f"{HL}{kind}/{value.lower()}").respond(json=stub("hashlookup")["found"])
    out, _ = await execute("vulns.hashlookup.hash", type_id, value)
    assert route.call_count == 1
    assert out[0].type_id == type_id and out[0].properties["hashlookup"] == "known"
    f = out[1]
    assert f.type_id == "rastro.File" and f.value == "example.dll"
    assert f.properties["product"] == "Example Suite" and f.properties["trust"] == 75
    assert f.properties["size"] == 12345 and f.link_label == "nombre conocido"


@respx.mock
async def test_hashlookup_404_is_unknown_never_malicious() -> None:
    respx.get(f"{HL}sha256/{SHA256}").respond(404, json={"message": "Non existing SHA-256"})
    out, ctx = await execute("vulns.hashlookup.hash", "rastro.Hash", SHA256)
    assert len(out) == 1 and out[0].properties == {"hashlookup": "unknown"}
    assert "malic" not in str(out[0]).lower() and ctx.raws


@respx.mock
async def test_hashlookup_known_without_name() -> None:
    respx.get(f"{HL}md5/{MD5}").respond(json=stub("hashlookup")["no_name"])
    out, _ = await execute("vulns.hashlookup.hash", "rastro.MD5Hash", MD5)
    assert len(out) == 1 and out[0].properties["hashlookup_trust"] == 50


@respx.mock
@pytest.mark.parametrize("value", ["abc", "g" * 32, "a" * 33, "a" * 128, "", MD5 + "\n"])
async def test_hashlookup_bad_length_no_request(value: str) -> None:
    route = respx.get(url__regex=r".*").respond(json={})
    await expect_source_error("vulns.hashlookup.hash", "rastro.Hash", value, "no es un hash")
    assert route.call_count == 0


@respx.mock
async def test_hashlookup_429_quota() -> None:
    respx.get(f"{HL}md5/{MD5}").respond(429, headers={"Retry-After": "30"})
    with pytest.raises(QuotaExhausted) as e:
        await execute("vulns.hashlookup.hash", "rastro.MD5Hash", MD5)
    assert e.value.source == "vulns.hashlookup" and e.value.retry_after == 30


def test_specs_use_their_source_and_no_key() -> None:
    for tid, src in [("epss", "epss"), ("osv", "osv"), ("hashlookup", "hashlookup")]:
        s = spec(f"vulns.{tid}." + ("hash" if tid == "hashlookup" else "cve"))
        assert s.source_id == src and not s.requires_api_key and not s.optional_api_key
        assert not s.active and not s.personal_data and s.rate_limit == "5/s"
