"""Contrato del paquete `registries` (F6b-1, E4): pasa el verificador común con `core`."""

from pathlib import Path

import pytest
from registries_tests_helpers import spec

from rastro_sdk.datasets_spec import dataset_specs
from rastro_sdk.loader import load_manifest
from rastro_sdk.verify import verify_package

PKG = Path(__file__).resolve().parents[1]
CORE = PKG.parent / "core"
TRANSFORMS = {
    "registries.gleif.organization": (False, "gleif", 604800),
    "registries.sec.organization": (False, "sec", 86400),
    "registries.wikidata.organization": (False, "wikidata", 604800),
    "registries.wikidata.person": (True, "wikidata", 604800),
    "registries.borme.company": (True, "boe", 0),
}


def test_contract_verifier_passes() -> None:
    report = verify_package(PKG, [CORE])
    assert report.ok, report.problems
    assert report.transforms == 8 and report.datasets == 2


def test_verifier_finds_core_without_with() -> None:
    assert verify_package(PKG).ok


def test_manifest() -> None:
    pkg = load_manifest(PKG)
    assert pkg.id == "registries" and pkg.manifest["enabled_by_default"] is True
    assert {d["id"] for d in pkg.manifest["depends"]} == {"core"}


@pytest.mark.parametrize(("tid", "expected"), TRANSFORMS.items())
def test_transforms_declaran_lo_que_dice_el_plan(tid: str, expected: tuple[bool, str, int]) -> None:
    personal, source, ttl = expected
    s = spec(tid)
    assert (s.personal_data, s.source_id, s.cache_ttl) == (personal, source, ttl)
    assert s.active is False and s.requires_api_key is None and s.optional_api_key is None
    assert s.version == "1.0.0" and s.display_name and s.description


def test_conjuntos_y_su_estado_por_defecto() -> None:
    sets = {d.id: d for d in dataset_specs(load_manifest(PKG))}
    assert set(sets) == {"registries.sec_tickers", "registries.borme"}
    sec, borme = sets["registries.sec_tickers"], sets["registries.borme"]
    assert (sec.mode, sec.enabled_by_default, sec.refresh_seconds) == ("snapshot", True, 86400)
    assert (sec.hosts, sec.max_bytes) == (("www.sec.gov",), 8 * 1024 * 1024)
    # Q1 del plan: el índice del BORME (datos personales) espera a que el admin lo encienda
    assert (borme.mode, borme.enabled_by_default, borme.refresh_seconds) == ("daily", False, 86400)
    assert (borme.hosts, borme.max_bytes) == (("www.boe.es",), 16 * 1024 * 1024)
    assert borme.day_urls == "datasets/borme_urls.py:urls_for_day"
    assert "no es oficial" in borme.description


def test_los_transforms_con_datos_personales_son_los_del_plan() -> None:
    personal = {tid for tid in TRANSFORMS if spec(tid).personal_data}
    assert personal == {"registries.wikidata.person", "registries.borme.company"}


def test_las_fuentes_con_contacto_y_limites() -> None:
    sources = {s["id"]: s for s in load_manifest(PKG).manifest["sources"]}
    assert {k for k, v in sources.items() if v.get("user_agent") == "contact"} == {
        "sec",
        "wikidata",
    }
    assert sources["gleif"]["rate_limits"] == ["1/s"] and sources["sec"]["rate_limits"] == ["10/s"]
    assert sources["wikidata"]["rate_limits"] == ["5/s"] and sources["wikidata"]["concurrency"] == 5
    assert all(s["auth"] == "none" for k, s in sources.items() if k != "companieshouse")
    for s in sources.values():
        assert spec(s["test_call"])  # la llamada de prueba existe
