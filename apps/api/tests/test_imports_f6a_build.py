"""F6 (F8, F48): el saneado de propiedades es lineal y acotado; la procedencia que trae un
fichero entra marcada como importada, nunca como registro propio del servidor."""

from typing import Any

import pytest

from rastro_api.core.imports import build as build_mod
from rastro_sdk.formats import ParsedEntity, ParsedGraph, ParsedLink
from tests.test_imports_build import RECORD, run


def test_f6sec_f8_mas_propiedades_que_el_tope_se_salta_sin_sanear(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def boom(*a: Any, **k: Any) -> str:
        raise AssertionError("no se sanea ni una propiedad de una entidad que ya sobra")

    monkeypatch.setattr(build_mod, "prop_name", boom)
    props = {f"p{i}": "x" for i in range(build_mod.MAX_RAW_PROPERTIES + 1)}
    out = run(
        ParsedGraph(
            entities=[ParsedEntity("a", "rastro.Domain", "a.com", properties=props, row=3)],
            links=[],
        )
    )
    assert out.entities == [] and out.skipped[0]["code"] == "too_many_properties"
    assert out.skipped[0]["row"] == 3


def test_f6sec_f8_enlace_con_demasiadas_propiedades_se_salta() -> None:
    props = {f"p{i}": "x" for i in range(build_mod.MAX_RAW_PROPERTIES + 1)}
    parsed = ParsedGraph(
        entities=[
            ParsedEntity("a", "rastro.Domain", "a.com"),
            ParsedEntity("b", "rastro.Domain", "b.com"),
        ],
        links=[ParsedLink("a", "b", properties=props)],
    )
    out = run(parsed)
    assert len(out.entities) == 2 and out.links == []
    assert out.skipped[0]["code"] == "too_many_properties"


def test_f6sec_f8_saneado_lineal_un_solo_conjunto_y_nombres_unicos(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[int] = []
    real = build_mod.prop_name

    def spy(raw: str, taken: set[str], *a: Any, **k: Any) -> str:
        seen.append(id(taken))
        return real(raw, taken, *a, **k)

    monkeypatch.setattr(build_mod, "prop_name", spy)
    raw = {f"a{'!' * i}": i + 1 for i in range(500)}  # los 500 nombres chocan en «a»
    names = build_mod._properties(raw)
    assert len(names) == 500 and set(names) >= {"a", "a_2", "a_500"}
    assert (
        len(set(seen)) == 1
    )  # el mismo conjunto en todas las llamadas: nada de set(out) por clave


def _imported(**over: Any) -> dict[str, Any]:
    rec = {
        "transform_id": "core.dns.domain_to_ipv4",
        "transform_version": "9",
        "run_id": None,
        "input_entity_id": None,
        "parameters": {"q": 1},
        "executed_by": "alice",
        "executed_at": "2099-01-01T00:00:00.000000Z",
        "source_name": "crt.sh",
        "source_url": "https://crt.sh",
        "raw_response_sha256": "a" * 64,
        "raw_response_ref": None,
    }
    return {**rec, **over}


def test_f6sec_f48_procedencia_importada_va_marcada_y_con_el_importador_como_actor() -> None:
    parsed = ParsedGraph(
        entities=[ParsedEntity("a", "rastro.Domain", "a.com", provenance=[_imported()])]
    )
    [e] = run(parsed).entities
    declared, own = e["_provenance"]
    assert declared["executed_by"] == RECORD["executed_by"] == "ana"  # el actor real
    assert declared["executed_at"] == RECORD["executed_at"]  # no la fecha que dice el fichero
    assert declared["transform_id"] == RECORD["transform_id"]
    assert declared["source_name"].startswith(build_mod.IMPORTED_PREFIX)
    assert declared["source_name"].endswith("crt.sh")
    claim = declared["parameters"]["declared_in_file"]
    assert claim["executed_by"] == "alice" and claim["executed_at"].startswith("2099")
    assert claim["transform_id"] == "core.dns.domain_to_ipv4"
    assert declared["id"] != own["id"]


def test_f6sec_f48_el_nombre_declarado_es_solo_texto() -> None:
    parsed = ParsedGraph(
        entities=[
            ParsedEntity("a", "rastro.Domain", "a.com", provenance=[_imported(executed_by="admin")])
        ]
    )
    [e] = run(parsed).entities
    assert e["_provenance"][0]["executed_by"] == "ana"
    assert e["_provenance"][0]["parameters"]["declared_in_file"]["executed_by"] == "admin"
