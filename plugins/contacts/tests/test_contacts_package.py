"""Contrato del paquete `contacts` (F6b-3): verificador común, manifiesto y avisos."""

from pathlib import Path

import pytest
from contacts_tests_helpers import PKG, spec

from rastro_sdk.loader import load_manifest
from rastro_sdk.verify import verify_package

CORE = PKG.parent / "core"
IDS = {
    "contacts.hunter.domain": "hunter",
    "contacts.hunter.verify": "hunter",
    "contacts.viewdns.reverse_whois": "viewdns",
    "contacts.whoisxml.reverse_whois": "whoisxml",
}


def test_contract_verifier_passes() -> None:
    report = verify_package(PKG, [CORE])
    assert report.ok, report.problems


def test_manifest() -> None:
    pkg = load_manifest(Path(PKG))
    m = pkg.manifest
    assert pkg.id == "contacts" and m["enabled_by_default"] is True and m["version"] == "0.1.0"
    assert {d["id"] for d in m["depends"]} == {"core"}
    sources = {s["id"]: s for s in m["sources"]}
    assert set(sources) == {"hunter", "viewdns", "whoisxml"}
    for s in sources.values():
        assert s["auth"] == "api_key" and s["key_url"].startswith("https://")
        assert s["test_call"] and s["license"] and s["quota"] and s["rate_limits"]
    assert "key_check" in sources["hunter"] and "key_check" in sources["whoisxml"]
    assert "key_check" not in sources["viewdns"]  # sin endpoint para comprobarla
    assert sources["whoisxml"]["key_check"]["auth"] == {"in": "query", "name": "apiKey"}


@pytest.mark.parametrize("tid", sorted(IDS))
def test_every_transform_is_off_personal_and_needs_its_key(tid: str) -> None:
    s = spec(tid)
    assert s.active is False and s.personal_data is True
    assert s.requires_api_key == IDS[tid] and s.source_id == IDS[tid]
    assert s.cache_ttl == 86400 and s.disclaimer and len(s.disclaimer) > 80
    assert s.rate_limit


def test_disclaimers_say_where_the_provider_is() -> None:
    assert "Francia" in (spec("contacts.hunter.domain").disclaimer or "")
    assert "Australia" in (spec("contacts.viewdns.reverse_whois").disclaimer or "")
    assert "EE. UU." in (spec("contacts.whoisxml.reverse_whois").disclaimer or "")
    assert "crédito" in (spec("contacts.whoisxml.reverse_whois").disclaimer or "")


def test_types() -> None:
    d = spec("contacts.hunter.domain")
    assert d.inputs == ("rastro.Domain",)
    assert set(d.outputs) == {"rastro.EmailAddress", "rastro.Person"}
    assert spec("contacts.hunter.verify").inputs == ("rastro.EmailAddress",)
    for tid in ("contacts.viewdns.reverse_whois", "contacts.whoisxml.reverse_whois"):
        assert set(spec(tid).inputs) == {
            "rastro.EmailAddress",
            "rastro.Person",
            "rastro.Organization",
        }
        assert spec(tid).outputs == ("rastro.Domain",)
