"""Adversarial F6b1-22 (BORME): analizador y `urls_for_day` declarados en el manifiesto.

Se cargan con rastro_sdk.datasets_spec, como hace el núcleo, y se alimentan con XML hostil:
mal formado, DTD/XXE/entidades, secciones ausentes, actos mezclados, provincias raras y párrafos
enormes. Lo que no se entiende queda como `other` con su texto; nada se inventa.
"""

import json
import time
from datetime import date

import pytest
from adv_borme_helpers import INTERNAL, PARSE, URLS, acts, all_valid, art, doc, names, parse

from rastro_sdk.datasets import check_record
from rastro_sdk.datasets_spec import function_problem

# ---- forma de las funciones declaradas ----------------------------------------------


def test_declared_functions_have_contract_shape() -> None:
    """F6b1-22/F6b1-04: parse es síncrona con 3 parámetros; urls_for_day, async con 2."""
    assert function_problem(PARSE, "parse", kind="parser") is None
    assert function_problem(URLS, "urls_for_day", kind="day_urls") is None


# ---- XML hostil ---------------------------------------------------------------------------------

BAD_XML = {
    "empty": b"",
    "not_xml": b"esto no es xml",
    "binary": bytes(range(256)) * 20,
    "truncated": doc(art(1, "X SL", "Nombramientos. Adm. Unico: A B."))[:140].encode(),
    "wrong_root": b"<?xml version='1.0'?><sanciones><x/></sanciones>",
    "html": b"<html><body><p class='articulo'>1 - X SL.</p></body></html>",
    "bom_only": b"\xef\xbb\xbf",
    "unclosed": b"<documento><metadatos><identificador>BORME-A-2024-1-28",
    "nul_bytes": b"<documento>\x00\x00</documento>",
    "deep_nesting": b"<a>" * 20000 + b"</a>" * 20000,
}


@pytest.mark.parametrize("label", list(BAD_XML))
def test_malformed_xml_never_internal_error(label: str) -> None:
    """F6b1-22: XML roto da un error claro o nada; nunca un KeyError/TypeError/recursión."""
    try:
        recs = parse(BAD_XML[label])
    except INTERNAL as exc:
        pytest.fail(f"{label}: fallo interno {type(exc).__name__}: {exc}")
    except Exception as exc:
        assert str(exc).strip(), "el error debe decir qué pasó"
        return
    assert recs == []


def test_dtd_with_internal_entity_is_not_expanded() -> None:
    """F6b1-22 / plan §5.2: un DTD con entidad interna no se expande en ningún registro."""
    xml = doc(
        art(1, "X &e; SL", "Nombramientos. Adm. Unico: &e; PEREZ."),
        extra='<!DOCTYPE d [<!ENTITY e "EXPANDIDO">]>',
    )
    try:
        recs = parse(xml)
    except Exception:
        return
    assert "EXPANDIDO" not in json.dumps([(r.name, r.data) for r in recs])


def test_xxe_external_entity_does_not_leak_files() -> None:
    """F6b1-22 / plan §5.2: `SYSTEM file:///etc/passwd` no filtra ficheros locales."""
    xml = doc(
        art(1, "X &x; SL", "Nombramientos. Adm. Unico: &x;."),
        extra='<!DOCTYPE d [<!ENTITY x SYSTEM "file:///etc/passwd">]>',
    )
    try:
        recs = parse(xml)
    except Exception:
        return
    assert "root:" not in json.dumps([(r.name, r.data) for r in recs])


def test_parameter_entity_and_network_entity_rejected() -> None:
    """F6b1-22: entidades de parámetro y a `http://` tampoco se resuelven."""
    xml = doc(
        art(1, "X SL", "Nombramientos. Adm. Unico: A B."),
        extra='<!DOCTYPE d [<!ENTITY % p SYSTEM "http://127.0.0.1:9/evil.dtd">%p;]>',
    )
    try:
        recs = parse(xml)
    except Exception:
        return
    assert recs == [] or all(check_record(r) is None for r in recs)


def test_billion_laughs_is_not_expanded_and_is_fast() -> None:
    """F6b1-22 / plan §5.2: expansión exponencial de entidades: rechazada, sin gastar memoria."""
    ents = '<!ENTITY a0 "lol">' + "".join(
        f'<!ENTITY a{i} "{f"&a{i - 1};" * 10}">' for i in range(1, 7)
    )
    xml = doc(
        art(1, "X &a6; SL", "Nombramientos. Adm. Unico: &a6;."), extra=f"<!DOCTYPE d [{ents}]>"
    )
    start = time.monotonic()
    try:
        recs = parse(xml)
    except Exception:
        recs = []
    assert time.monotonic() - start < 10
    assert not any("lollol" in json.dumps([r.name, r.data]) for r in recs)


def test_quadratic_blowup_attributes_do_not_hang() -> None:
    """F6b1-22: una entidad enorme repetida miles de veces no cuelga el analizador."""
    big = "A" * 50_000
    xml = doc(
        art(1, "X SL", "&b;" * 2000),
        extra=f'<!DOCTYPE d [<!ENTITY b "{big}">]>',
    )
    start = time.monotonic()
    try:
        recs = parse(xml)
    except Exception:
        recs = []
    assert time.monotonic() - start < 10
    assert all(len(json.dumps(r.data)) <= 16 * 1024 for r in recs)


# ---- estructura incompleta -----------------------------------------------------------------------


@pytest.mark.parametrize(
    "body",
    [
        "",
        '<p class="articulo">1 - X SL.</p>',
        '<p class="parrafo">Nombramientos. Adm. Unico: A B.</p>',
        '<p class="articulo"></p><p class="parrafo"></p>',
        '<p class="articulo">sin numero ni guion</p><p class="parrafo">x</p>',
        '<p class="articulo">abc - X SL.</p><p class="parrafo">Nombramientos. Adm. Unico: A B.</p>',
        '<p class="articulo">- .</p><p class="parrafo">.</p>',
        '<p class="otra">1 - X SL.</p>',
        "<div>" + art(1, "X SL", "Nombramientos. Adm. Unico: A B.") + "</div>",
    ],
)
def test_missing_sections_do_not_crash(body: str) -> None:
    """F6b1-22: faltan artículos, párrafos o números: sin fallo interno y registros válidos."""
    try:
        recs = parse(doc(body))
    except INTERNAL as exc:
        pytest.fail(f"fallo interno {type(exc).__name__}: {exc}")
    except Exception:
        return
    all_valid(recs)


def test_missing_metadata_is_a_clear_error_or_empty() -> None:
    """F6b1-22: sin `metadatos` el error nombra el problema (no un AttributeError)."""
    xml = (
        "<documento><texto>"
        + art(1, "X SL", "Nombramientos. Adm. Unico: A B.")
        + "</texto></documento>"
    )
    try:
        recs = parse(xml)
    except INTERNAL as exc:
        pytest.fail(f"fallo interno {type(exc).__name__}")
    except Exception as exc:
        assert str(exc).strip()
        return
    assert recs == []


@pytest.mark.parametrize(
    "fecha", ["", "no-es-fecha", "20241340", "00000000", "2024-01-02", "9" * 40]
)
def test_bad_publication_date_never_invents_one(fecha: str) -> None:
    """F6b1-22: una fecha imposible no acaba como fecha inventada en los registros."""
    try:
        recs = parse(doc(art(1, "X SL", "Nombramientos. Adm. Unico: A B."), fecha=fecha))
    except INTERNAL as exc:
        pytest.fail(f"fallo interno {type(exc).__name__}")
    except Exception:
        return
    for r in recs:
        d = r.data.get("date")
        if d is not None:
            date.fromisoformat(d)


# ---- actos mezclados -----------------------------------------------------------------------------


def test_ceses_and_nombramientos_stay_separate() -> None:
    """F6b1-22: en un anuncio con ceses y nombramientos, cada nombre queda en su acto."""
    text = (
        "Ceses/Dimisiones. Adm. Unico: SALIDA UNO. Adm. Solid.: SALIDA DOS. "
        "Nombramientos. Adm. Unico: ENTRA UNO. Reelecciones. Auditor: REELEGIDO TRES. "
        "Revocaciones. Apo.Man.Soli: REVOCADO CUATRO."
    )
    (rec,) = parse(doc(art(7, "MIXTA SL", text)))
    by_label = {a["label"].split("/")[0]: a for a in acts(rec)}
    assert set(names(by_label["Ceses"])) == {"SALIDA UNO", "SALIDA DOS"}
    assert names(by_label["Nombramientos"]) == ["ENTRA UNO"]
    assert names(by_label["Reelecciones"]) == ["REELEGIDO TRES"]
    assert names(by_label["Revocaciones"]) == ["REVOCADO CUATRO"]
    types = {a["label"].split("/")[0]: a["type"] for a in acts(rec)}
    assert len(set(types.values())) == len(types), "tipos de acto distintos por epígrafe"


def test_same_person_cessation_then_appointment_is_not_merged() -> None:
    """F6b1-22: quien cesa y se nombra de nuevo aparece en dos actos distintos."""
    text = "Ceses/Dimisiones. Adm. Unico: PEREZ LUIS. Nombramientos. Adm. Unico: PEREZ LUIS."
    (rec,) = parse(doc(art(1, "X SL", text)))
    assert len(acts(rec)) == 2
    assert {a["type"] for a in acts(rec)} >= {"cessation", "appointment"}


def test_unknown_text_stays_other_with_its_text_and_invents_nothing() -> None:
    """F6b1-22: lo que no entiende queda como `other` con su texto, sin cargos ni personas."""
    text = "Fe de erratas. Zxq texto inexplicable 12345 sin estructura."
    (rec,) = parse(doc(art(1, "X SL", text)))
    (act,) = acts(rec)
    assert act["type"] == "other"
    assert "inexplicable" in json.dumps(act, ensure_ascii=False)
    assert not act.get("appointments")


def test_garbage_paragraph_invents_no_appointments() -> None:
    """F6b1-22: un párrafo sin epígrafes reconocibles no produce personas."""
    (rec,) = parse(doc(art(1, "X SL", "lorem ipsum dolor: SIT AMET; consectetur: ADIPISCING.")))
    for act in acts(rec):
        assert act["type"] == "other"
        assert not act.get("appointments")


def test_person_vs_company_appointee_kind() -> None:
    """F6b1-22: el nombrado puede ser sociedad: `kind` lo distingue de una persona."""
    text = "Nombramientos. Adm. Unico: INVERSIONES FALSAS SL. Adm. Solid.: PEREZ GARCIA ANA."
    (rec,) = parse(doc(art(1, "X SL", text)))
    kinds = {a["name"]: a["kind"] for a in acts(rec)[0]["appointments"]}
    assert kinds["INVERSIONES FALSAS SL"] == "organization"
    assert kinds["PEREZ GARCIA ANA"] == "person"


def test_duplicate_article_numbers_get_unique_keys() -> None:
    """F6b1-22/F6b1-07: dos anuncios con el mismo número no pisan su clave."""
    body = art(1, "X SL", "Nombramientos. Adm. Unico: A B.") * 3
    recs = parse(doc(body))
    assert len(recs) == 3
    all_valid(recs)


def test_hostile_text_in_names_is_kept_as_data() -> None:
    """F6b1-22: marcado, SQL y saltos en nombres no rompen ni se interpretan."""
    text = "Nombramientos. Adm. Unico: <script>alert(1)</script> '; DROP TABLE x;--."
    try:
        recs = parse(doc(art(1, "X SL", text.replace("<", "&lt;").replace(">", "&gt;"))))
    except INTERNAL as exc:
        pytest.fail(f"fallo interno {type(exc).__name__}")
    all_valid(recs)


def test_latin1_encoded_file_keeps_accents() -> None:
    """F6b1-22: un XML declarado en ISO-8859-1 conserva ñ y acentos."""
    xml = doc(art(1, "PEÑA Y MUÑOZ SL", "Nombramientos. Adm. Unico: NÚÑEZ SÁNCHEZ JOSÉ.")).replace(
        'encoding="UTF-8"', 'encoding="ISO-8859-1"'
    )
    (rec,) = parse(xml.encode("latin-1"))
    assert rec.name == "PEÑA Y MUÑOZ SL"
    assert names(acts(rec)[0]) == ["NÚÑEZ SÁNCHEZ JOSÉ"]


# ---- provincias raras ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("ident", "titulo"),
    [
        ("BORME-A-2024-1-99", "PROVINCIA INEXISTENTE"),
        ("BORME-A-2024-1-00", ""),
        ("BORME-A-2024-1-XX", "A CORUÑA"),
        ("BORME-A-2024-1-35", "PALMAS (LAS)"),
        ("BORME-A-2024-1-07", "ILLES BALEARS"),
        ("BORME-A-2024-1-38", "SANTA CRUZ DE TENERIFE"),
        ("BORME-A-2024-1-51", "CEUTA"),
        ("BORME-A-2024-1-52", "<>&\"' ‮"),
        ("BORME-A-2024-1-1", "X" * 5000),
        ("BORME-C-2024-1-28", "MADRID"),
    ],
)
def test_weird_provinces_do_not_break_records(ident: str, titulo: str) -> None:
    """F6b1-22: provincias raras o vacías dan registros válidos y claves únicas."""
    xml = doc(
        art(1, "X SL", "Nombramientos. Adm. Unico: A B."),
        ident=ident,
        titulo=titulo.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"),
    )
    try:
        recs = parse(xml, ident=ident)
    except INTERNAL as exc:
        pytest.fail(f"fallo interno {type(exc).__name__}")
    except Exception as exc:
        assert str(exc).strip()
        return
    all_valid(recs)
    for r in recs:
        prov = r.data.get("province")
        assert prov is None or isinstance(prov, str)


# ---- tamaños -------------------------------------------------------------------------------------


def test_huge_paragraph_yields_valid_bounded_records() -> None:
    """F6b1-22/F6b1-06: 100 000 nombres en un párrafo: o registro válido (≤ 16 KiB) o descartado."""
    text = (
        "Nombramientos. Adm. Unico: "
        + "; ".join(f"PERSONA NUMERO {i}" for i in range(100_000))
        + "."
    )
    start = time.monotonic()
    recs = parse(doc(art(1, "GIGANTE SL", text)))
    assert time.monotonic() - start < 30
    all_valid(recs)


def test_five_megabyte_paragraph_without_structure() -> None:
    """F6b1-22: 5 MB de texto sin epígrafes no revienta ni crece sin límite."""
    recs = parse(doc(art(1, "RELLENO SL", "palabra " * 700_000)))
    all_valid(recs)
    for r in recs:
        assert len(json.dumps(r.data)) <= 16 * 1024


def test_very_long_company_and_person_names() -> None:
    """F6b1-22: nombres de 5000 caracteres no producen registros inválidos."""
    long_name = "A" * 5000
    recs = parse(doc(art(1, long_name + " SL", f"Nombramientos. Adm. Unico: {long_name}.")))
    all_valid(recs)


def test_twenty_thousand_articles_stream_in_time() -> None:
    """F6b1-22: 20 000 anuncios se procesan en tiempo razonable y con claves únicas."""
    body = "".join(
        art(i, f"EMPRESA {i} SL", "Nombramientos. Adm. Unico: ZZ YY.") for i in range(1, 20_001)
    )
    start = time.monotonic()
    recs = parse(doc(body))
    assert time.monotonic() - start < 60
    assert len(recs) == 20_000
    all_valid(recs)


def test_control_characters_never_reach_records() -> None:
    """F6b1-22/F6b1-06: caracteres invisibles o de control válidos en XML: registros válidos."""
    text = "Nombramientos. Adm. Unico: ANA\u200b\u2028 PEREZ\u202e\x85."
    recs = parse(doc(art(1, "CTRL\u200b\x85 SL", text)))
    all_valid(recs)
