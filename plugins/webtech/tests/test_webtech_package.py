"""Contrato del paquete `webtech` (F6b-2 D1 y D5): verificador, activación y fuentes."""

from pathlib import Path

from webtech_tests_helpers import BUILTWITH, PKG, WAPP, spec

from rastro_sdk.datasets_spec import dataset_specs
from rastro_sdk.loader import load_manifest
from rastro_sdk.verify import verify_package

CORE = PKG.parent / "core"


def test_contract_verifier_passes() -> None:
    report = verify_package(PKG, [CORE])
    assert report.ok, report.problems


def test_enabled_by_default_and_depends_on_core() -> None:
    pkg = load_manifest(PKG)
    assert pkg.id == "webtech" and pkg.manifest["enabled_by_default"] is True
    assert pkg.manifest["disclaimer"] is None
    assert {d["id"] for d in pkg.manifest["depends"]} == {"core"}


def test_wappalyzer_is_active_without_key() -> None:
    s = spec(WAPP)
    assert s.active is True and s.requires_api_key is None and s.personal_data is False
    assert s.source_id == "wappalyzer"
    assert set(s.datasets) == {"webtech.fingerprints", "webtech.fingerprints_rz"}
    assert s.outputs == ("rastro.Technology",) or list(s.outputs) == ["rastro.Technology"]


def test_builtwith_needs_key_and_is_passive() -> None:
    s = spec(BUILTWITH)
    assert s.active is False and s.requires_api_key == "builtwith"
    assert s.source_id == "builtwith" and s.personal_data is False
    assert s.disclaimer and "crédito" in s.disclaimer and "BuiltWith" in s.disclaimer


def _source(sid: str) -> dict:  # type: ignore[type-arg]
    return next(s for s in load_manifest(PKG).manifest["sources"] if s["id"] == sid)


def test_wappalyzer_source_attribution_is_gpl() -> None:
    src = _source("wappalyzer")
    assert src["auth"] == "none" and src["attribution_required"] is True
    assert "GPL-3.0" in src["attribution"] and "webappanalyzer" in src["attribution"]
    assert "GPL-3.0" in src["license"]


def test_builtwith_source_declares_key_url_and_free_check() -> None:
    src = _source("builtwith")
    assert src["auth"] == "api_key" and src["key_url"].startswith("https://")
    check = src["key_check"]
    assert check["url"].startswith("https://api.builtwith.com/")
    assert check["cost"] == "none" and check["auth"]["in"] == "query"
    assert src["docs_url"] and src["license"] and src["quota"] and src["test_call"] == BUILTWITH


def test_datasets_refresh_weekly_from_github_only() -> None:
    specs = {d.id: d for d in dataset_specs(load_manifest(PKG))}
    assert set(specs) == {"webtech.fingerprints", "webtech.fingerprints_rz"}
    letters: set[str] = set()
    for d in specs.values():
        assert d.refresh_seconds == 7 * 86400 and d.hosts == ("raw.githubusercontent.com",)
        assert d.source == "wappalyzer" and d.enabled_by_default
        for url in d.urls:
            assert url.startswith("https://raw.githubusercontent.com/enthec/webappanalyzer/")
            if "/technologies/" in url:
                letters.add(url.rsplit("/", 1)[-1].removesuffix(".json"))
    assert letters == {"_", *"abcdefghijklmnopqrstuvwxyz"}  # todas las huellas, sin repetir
    assert sum(len(d.urls) for d in specs.values()) == 28
    assert any(u.endswith("/categories.json") for u in specs["webtech.fingerprints"].urls)


def test_fingerprints_are_not_vendored() -> None:
    """Las huellas (GPL-3.0) no se copian al repositorio, que es MIT."""
    big = [p for p in PKG.rglob("*.json") if p.stat().st_size > 20_000]
    assert big == []


def test_readme_names_the_gpl_source() -> None:
    text = (PKG / "README.md").read_text(encoding="utf-8")
    assert "GPL-3.0" in text and "enthec/webappanalyzer" in text and "BuiltWith" in text


def test_files_are_small() -> None:
    for p in Path(PKG).rglob("*.py"):
        assert len(p.read_text(encoding="utf-8").splitlines()) <= 500, p
