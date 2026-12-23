"""Contrato del paquete `people` (F6b-3): pasa el verificador común, con `core` de dependencia."""

from pathlib import Path

from people_tests_helpers import EMAILS_TID, GRAVATAR_TID, USER_TID, spec

from rastro_sdk.loader import load_manifest
from rastro_sdk.verify import verify_package

PKG = Path(__file__).resolve().parents[1]
CORE = PKG.parent / "core"


def test_contract_verifier_passes() -> None:
    report = verify_package(PKG, [CORE])
    assert report.ok, report.problems


def test_manifest() -> None:
    pkg = load_manifest(PKG)
    assert pkg.id == "people" and pkg.manifest["enabled_by_default"] is True
    assert {d["id"] for d in pkg.manifest["depends"]} == {"core"}
    sources = {s["id"]: s for s in pkg.manifest["sources"]}
    assert set(sources) == {"github", "gravatar"}
    assert sources["github"]["key_check"]["url"] == "https://api.github.com/rate_limit"
    assert "key_check" not in sources["gravatar"]
    assert all("(verificado el 23/12/2026)" in s["quota"] for s in sources.values())


def test_every_transform_is_personal_inactive_and_cached() -> None:
    for tid in (USER_TID, EMAILS_TID, GRAVATAR_TID):
        s = spec(tid)
        assert s.personal_data is True and s.active is False and s.cache_ttl == 86400
        assert s.disclaimer and "EE. UU." in s.disclaimer
        assert s.optional_api_key and s.requires_api_key is None
    assert spec(USER_TID).inputs == ("rastro.Username", "rastro.Alias")
    assert spec(EMAILS_TID).inputs == ("rastro.Username",)
    assert spec(GRAVATAR_TID).inputs == ("rastro.EmailAddress",)
