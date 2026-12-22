"""Contrato del paquete `breaches` (F6b-1): pasa el verificador común, con `core` de dependencia."""

from pathlib import Path

from rastro_sdk.loader import load_manifest
from rastro_sdk.verify import verify_package

PKG = Path(__file__).resolve().parents[1]
CORE = PKG.parent / "core"


def test_contract_verifier_passes() -> None:
    report = verify_package(PKG, [CORE])
    assert report.ok, report.problems


def test_verifier_finds_core_without_with() -> None:
    assert verify_package(PKG).ok


def test_manifest() -> None:
    pkg = load_manifest(PKG)
    assert pkg.id == "breaches" and pkg.manifest["enabled_by_default"] is True
    assert {d["id"] for d in pkg.manifest["depends"]} == {"core"}
