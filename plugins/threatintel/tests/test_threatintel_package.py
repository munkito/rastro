"""Contrato del paquete `threatintel` (F6b-2 E3): verificador, manifiesto y avisos."""

from pathlib import Path

from threatintel_cases import CASES
from threatintel_tests_helpers import all_ids, spec

from rastro_sdk.loader import load_manifest
from rastro_sdk.verify import verify_package

PKG = Path(__file__).resolve().parents[1]
CORE = PKG.parent / "core"


def test_contract_verifier_passes() -> None:
    report = verify_package(PKG, [CORE])
    assert report.ok, report.problems


def test_manifest_is_off_by_default_with_disclaimer() -> None:
    pkg = load_manifest(PKG)
    assert pkg.manifest["enabled_by_default"] is False
    text = pkg.manifest["disclaimer"]
    for needle in ("no comercial", "salen", "responsable", "nunca se envían"):
        assert needle in text or needle.replace("salen", "sale") in text
    assert {d["id"] for d in pkg.manifest["depends"]} == {"core"}


def test_sources_have_key_url_check_and_license() -> None:
    sources = {s["id"]: s for s in load_manifest(PKG).manifest["sources"]}
    assert set(sources) == {"abusech", "otx", "urlscan", "hybrid", "pulsedive"}
    for s in sources.values():
        assert s["auth"] == "api_key" and s["key_url"].startswith("https://")
        assert s["license"] and s["quota"] and s["docs_url"] and s["test_call"] in all_ids()
        assert s["key_check"]["url"].startswith("https://")
    assert sources["pulsedive"]["key_check"]["cost"] == "quota"
    assert sources["abusech"]["key_check"]["form"]["query"] == "get_info"
    assert sources["hybrid"]["key_check"]["headers"] == {"User-Agent": "Falcon Sandbox"}


def test_every_transform_is_keyed_inactive_and_documented() -> None:
    sources = {s["id"] for s in load_manifest(PKG).manifest["sources"]}
    assert len(all_ids()) == len(CASES) == 9
    for tid in all_ids():
        s = spec(tid)
        assert s.active is False and s.personal_data is False
        assert s.requires_api_key in sources and s.source_id == s.requires_api_key
        assert s.disclaimer and "responsable" in s.disclaimer
        assert s.description and s.display_name


def test_no_transform_can_publish_a_scan_or_sample() -> None:
    for py in (PKG / "transforms").glob("*.py"):
        code = py.read_text()
        assert "/scan/" not in code.replace("`/api/v1/scan/`", "")
        assert "/submit" not in code.replace("`/submit/*`", "")
        assert ".post(" not in code or py.name in {"_common.py"}
