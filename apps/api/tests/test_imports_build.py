"""De `ParsedGraph` a altas del motor (F4a-PLAN §1.2): validación, desconocidos, enlaces y topes."""

from typing import Any

import pytest

from rastro_api.core.catalog import load_catalog_service
from rastro_api.core.imports.build import TooMany, build, prop_name
from rastro_sdk.formats import ParsedEntity, ParsedGraph, ParsedLink, Skipped

CAT = load_catalog_service()
RECORD: dict[str, Any] = {
    "transform_id": "import.core.table",
    "transform_version": "1",
    "run_id": "00000000-0000-0000-0000-000000000001",
    "input_entity_id": None,
    "parameters": {"filename": "a.csv"},
    "executed_by": "ana",
    "executed_at": "2026-12-19T10:00:00.000000Z",
    "source_name": "Importado de a.csv",
    "source_url": None,
    "raw_response_sha256": "0" * 64,
    "raw_response_ref": None,
}


def run(parsed: ParsedGraph, **kw: Any) -> Any:
    args: dict[str, Any] = {
        "record": RECORD,
        "origin": (1000.0, 0.0),
        "max_entities": 100_000,
        "max_links": 200_000,
    }
    return build(parsed, CAT, **{**args, **kw})


def test_entidad_valida_lleva_su_procedencia() -> None:
    out = run(ParsedGraph(entities=[ParsedEntity("a", "rastro.Domain", "Example.com", x=1, y=2)]))
    [e] = out.entities
    assert (e["type_id"], e["value"], e["x"], e["y"]) == ("rastro.Domain", "Example.com", 1, 2)
    [rec] = e["_provenance"]
    assert rec["source_name"] == "Importado de a.csv" and len(rec["id"]) == 36


def test_valor_invalido_se_salta_con_su_fila() -> None:
    parsed = ParsedGraph(
        entities=[
            ParsedEntity("a", "rastro.IPv4Address", "no es una ip", row=7),
            ParsedEntity("b", "rastro.IPv4Address", "10.0.0.1", row=8),
        ]
    )
    out = run(parsed)
    assert [e["value"] for e in out.entities] == ["10.0.0.1"]
    assert out.skipped_count == 1 and out.skipped[0]["row"] == 7
    # el motivo dice qué tipo esperaba, y la web lo traduce con el código y el tipo
    assert out.skipped[0] == {
        "row": 7,
        "reason": "«no es una ip» no es válido como Dirección IPv4",
        "code": "invalid_value",
        "type_id": "rastro.IPv4Address",
        "value": "no es una ip",
    }


def test_valor_con_caracteres_de_control_se_muestra_sin_ellos() -> None:
    """Postgres no guarda NUL en JSONB: el valor que se enseña en el resumen va sin controles."""
    out = run(
        ParsedGraph(entities=[ParsedEntity("a", "rastro.Domain", "ex\x00am\x1bple.com", row=2)])
    )
    [skip] = out.skipped
    assert skip["value"] == "ex�am�ple.com"
    assert "\x00" not in skip["reason"] and "\x1b" not in skip["reason"]


def test_tipo_desconocido_entra_como_unknown() -> None:
    out = run(ParsedGraph(entities=[ParsedEntity("a", "maltego.Rara", "x", {"k": 1})]))
    [e] = out.entities
    assert e["type_id"] == "rastro.Unknown"
    assert e["properties"] == {"k": 1, "tipo_origen": "maltego.Rara"}
    assert any("maltego.Rara" in w for w in out.warnings)


def test_nombres_de_propiedad_saneados() -> None:
    assert prop_name("Fecha de Alta", set()) == "fecha_de_alta"
    assert prop_name("1ª columna", set()) == "p_1_columna"
    assert prop_name("x", {"x"}) == "x_2"
    assert prop_name("!!!", set()) == "propiedad"
    assert len(prop_name("a" * 200, set())) == 64


def test_propiedades_vacias_se_quitan() -> None:
    out = run(ParsedGraph(entities=[ParsedEntity("a", "rastro.Phrase", "x", {"a": "", "b": None})]))
    assert out.entities[0]["properties"] == {}


def test_enlaces_entre_refs_y_extremo_que_falta() -> None:
    parsed = ParsedGraph(
        entities=[
            ParsedEntity("a", "rastro.Domain", "a.com"),
            ParsedEntity("b", "rastro.Domain", "b.com"),
            ParsedEntity("c", "rastro.IPv4Address", "mal", row=3),
        ],
        links=[ParsedLink("a", "b", "x", count=3, manual=False), ParsedLink("a", "c")],
    )
    out = run(parsed)
    [lk] = out.links
    assert (lk["source_id"], lk["target_id"], lk["_count"], lk["_manual"]) == ("e0", "e1", 3, False)
    assert out.skipped_count == 1  # la entidad mala; su enlace va como aviso, no cuenta dos veces
    assert out.warnings == ["Enlaces que no entran porque se saltó uno de sus extremos: 1"]


@pytest.mark.parametrize(
    "bad",
    [
        {"label": "x" * 10_000},
        {"direction": "arriba"},
        {"thickness": 99},
        {"color": "rojo"},
    ],
)
def test_enlace_invalido_se_salta(bad: dict[str, Any]) -> None:
    parsed = ParsedGraph(
        entities=[ParsedEntity("a", "rastro.Phrase", "a"), ParsedEntity("b", "rastro.Phrase", "b")],
        links=[ParsedLink("a", "b", **bad)],
    )
    out = run(parsed)
    assert out.links == [] and out.skipped_count == 1


@pytest.mark.parametrize(
    "bad",
    [
        {"weight": 101},
        {"bookmark": "fucsia"},
        {"note": "x" * 100_001},
        {"overlays": [{"kind": "nada"}]},
        {"value": ""},
        {"value": "x" * 2049},
    ],
)
def test_entidad_invalida_se_salta(bad: dict[str, Any]) -> None:
    kw = {"ref": "a", "type_id": "rastro.Phrase", "value": "v", **bad}
    out = run(ParsedGraph(entities=[ParsedEntity(**kw)]))
    assert out.entities == [] and out.skipped_count == 1


def test_ref_repetida() -> None:
    parsed = ParsedGraph(
        entities=[ParsedEntity("a", "rastro.Phrase", "x"), ParsedEntity("a", "rastro.Phrase", "y")]
    )
    out = run(parsed)
    assert len(out.entities) == 1 and out.skipped_count == 1


def test_sin_posicion_van_en_rejilla_a_la_derecha() -> None:
    parsed = ParsedGraph(
        entities=[ParsedEntity(str(i), "rastro.Phrase", f"v{i}") for i in range(5)]
    )
    out = run(parsed)
    xs = {e["x"] for e in out.entities}
    assert min(xs) == 1000.0 and len({(e["x"], e["y"]) for e in out.entities}) == 5


def test_posicion_no_finita_se_recoloca() -> None:
    out = run(ParsedGraph(entities=[ParsedEntity("a", "rastro.Phrase", "v", x=float("nan"), y=1)]))
    assert out.entities[0]["x"] == 1000.0


def test_tope_de_entidades_rechaza_entera() -> None:
    parsed = ParsedGraph(
        entities=[ParsedEntity(str(i), "rastro.Phrase", f"v{i}") for i in range(4)]
    )
    with pytest.raises(TooMany):
        run(parsed, max_entities=3)


def test_procedencia_original_con_ids_nuevos_y_la_incompleta_se_descarta() -> None:
    orig = {**RECORD, "id": "11111111-1111-1111-1111-111111111111", "transform_id": "core.dns.x"}
    e = ParsedEntity("a", "rastro.Phrase", "v", provenance=[orig, {"id": "x"}])
    out = run(ParsedGraph(entities=[e]))
    provs = out.entities[0]["_provenance"]
    # lo que declara el fichero se conserva, pero marcado (F6 · F48)
    assert [p["transform_id"] for p in provs] == ["import.core.table"] * 2
    assert provs[0]["parameters"]["declared_in_file"]["transform_id"] == "core.dns.x"
    assert provs[0]["id"] != orig["id"]
    assert any("incompleto" in w for w in out.warnings)


def test_saltadas_del_formato_y_tope_de_lista() -> None:
    parsed = ParsedGraph(skipped=[Skipped(i, "mal") for i in range(1, 151)])
    out = run(parsed)
    assert out.skipped_count == 150 and len(out.skipped) == 100


def test_enlace_de_entidad_saltada_no_cuenta_dos_veces() -> None:
    pg = ParsedGraph(
        entities=[
            ParsedEntity(ref="a", type_id="rastro.Domain", value="ok.example", row=2),
            ParsedEntity(ref="b", type_id="rastro.IPv4Address", value="no-es-ip", row=2),
        ],
        links=[ParsedLink(source="a", target="b"), ParsedLink(source="a", target="zz")],
    )
    built = run(pg)
    assert built.skipped_count == 2  # la IP inválida y el enlace a una referencia inexistente
    assert any("extremos: 1" in w for w in built.warnings)
