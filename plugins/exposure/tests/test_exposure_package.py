"""Contrato del paquete `exposure` (F6b-2 E4): verificador, activación y avisos."""

from exposure_tests_helpers import PKG, spec

from rastro_sdk.loader import load_manifest
from rastro_sdk.verify import verify_package

CORE = PKG.parent / "core"
IDS = [
    "exposure.shodan.host",
    "exposure.censys.host",
    "exposure.securitytrails.subdomains",
    "exposure.securitytrails.dns_history",
    "exposure.netlas.host",
    "exposure.criminalip.ip",
]


def test_contract_verifier_passes() -> None:
    report = verify_package(PKG, [CORE])
    assert report.ok, report.problems


def test_manifest_off_by_default_with_disclaimer() -> None:
    pkg = load_manifest(PKG)
    assert pkg.manifest["enabled_by_default"] is False
    text = pkg.manifest["disclaimer"]
    assert "terceros" in text and "proveedor" in text and "licencias" in text and "cuotas" in text


def test_sources_declare_key_url_and_check() -> None:
    for src in load_manifest(PKG).manifest["sources"]:
        assert src["auth"] == "api_key"
        assert src["key_url"].startswith("https://")
        assert src["key_check"]["cost"] in {"none", "quota"}
        assert src["license"] and src["quota"] and src["docs_url"] and src["test_call"]


def test_transforms_keyed_inactive_and_disclaimed() -> None:
    for tid in IDS:
        s = spec(tid)
        assert s.active is False and s.requires_api_key == s.source_id
        assert s.disclaimer and "sale al proveedor" in s.disclaimer
