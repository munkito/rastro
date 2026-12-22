"""Adversarial F6b1-23/F6b1-06 (sanciones): analizadores de la UE, OFAC y ONU con XML hostil.

Se cargan con rastro_sdk.datasets_spec. Se comprueba: DTD/XXE/entidades rechazadas, raíces
equivocadas, listas vacías, 100 000 entradas, nombres extremos y separación persona/organización.
"""

import json
import time
from collections.abc import Callable

import pytest
from adv_sanctions_helpers import (
    INTERNAL,
    PARSERS,
    eu_entity,
    eu_xml,
    ofac_entry,
    ofac_xml,
    parse_xml,
    un_entity,
    un_individual,
    un_xml,
)

from rastro_sdk.datasets import DatasetRecordIn, check_record
from rastro_sdk.datasets_spec import function_problem

Build = Callable[..., str]

# (analizador, constructor de un XML con una persona y una organización, y un DTD de relleno)
KINDS = ("eu_fsf", "ofac", "un_sc")


def one_each(kind: str, person: str = "Ana Perez", org: str = "Corp Ficticia SA") -> str:
    if kind == "ofac":
        return ofac_xml(
            [ofac_entry(1, person.split()[-1], person.split()[0]), ofac_entry(2, org, typ="Entity")]
        )
    if kind == "un_sc":
        return un_xml(un_individual(1, person.split()[0], person.split()[-1]), un_entity(2, org))
    return eu_xml([eu_entity(1, person), eu_entity(2, org, "enterprise")])


def with_extra(kind: str, extra: str) -> str:
    """El XML mínimo de `kind` con `extra` (un DOCTYPE) tras la declaración XML."""
    if kind == "ofac":
        return ofac_xml([ofac_entry(1, "&e;", "Ana")], extra)
    if kind == "un_sc":
        return un_xml(un_individual(1, "&e;", "Perez"), "", extra)
    return eu_xml([eu_entity(1, "&e;")], extra)


def dump(recs: list[DatasetRecordIn]) -> str:
    return json.dumps([(r.name, r.aliases, r.data) for r in recs], ensure_ascii=False)


def valid(recs: list[DatasetRecordIn]) -> None:
    for r in recs:
        assert check_record(r) is None, check_record(r)
    keys = [(r.kind, r.key) for r in recs]
    assert len(keys) == len(set(keys)), "claves repetidas"


@pytest.mark.parametrize("kind", KINDS)
def test_parser_has_contract_shape(kind: str) -> None:
    """F6b1-04: el analizador es síncrono con (files, settings, partition)."""
    assert function_problem(PARSERS[kind], kind, kind="parser") is None


@pytest.mark.parametrize("kind", KINDS)
def test_dtd_entities_are_not_expanded(kind: str) -> None:
    """Plan §5.2: un DTD con entidad interna no se expande en ningún registro."""
    xml = with_extra(kind, '<!DOCTYPE d [<!ENTITY e "EXPANDIDA">]>')
    try:
        recs = parse_xml(kind, xml)
    except INTERNAL as exc:
        pytest.fail(f"fallo interno {type(exc).__name__}")
    except Exception:
        return
    assert "EXPANDIDA" not in dump(recs)


@pytest.mark.parametrize("kind", KINDS)
def test_xxe_does_not_leak_local_files(kind: str) -> None:
    """Plan §5.2: `SYSTEM file:///etc/passwd` no se resuelve."""
    xml = with_extra(kind, '<!DOCTYPE d [<!ENTITY e SYSTEM "file:///etc/passwd">]>')
    try:
        recs = parse_xml(kind, xml)
    except INTERNAL as exc:
        pytest.fail(f"fallo interno {type(exc).__name__}")
    except Exception:
        return
    assert "root:" not in dump(recs)


@pytest.mark.parametrize("kind", KINDS)
def test_billion_laughs_is_rejected_quickly(kind: str) -> None:
    """Plan §5.2: expansión exponencial de entidades: sin expandir y en pocos segundos."""
    ents = '<!ENTITY a0 "lol">' + "".join(
        f'<!ENTITY a{i} "{f"&a{i - 1};" * 10}">' for i in range(1, 7)
    )
    xml = with_extra(kind, f"<!DOCTYPE d [{ents}]>").replace("&e;", "&a6;")
    start = time.monotonic()
    try:
        recs = parse_xml(kind, xml)
    except INTERNAL as exc:
        pytest.fail(f"fallo interno {type(exc).__name__}")
    except Exception:
        recs = []
    assert time.monotonic() - start < 10
    assert "lollol" not in dump(recs)


@pytest.mark.parametrize("kind", KINDS)
def test_external_dtd_and_parameter_entity_not_fetched(kind: str) -> None:
    """Plan §5.2: ni DTD externo ni entidades de parámetro a `http://` se resuelven."""
    extra = '<!DOCTYPE d SYSTEM "http://127.0.0.1:9/x.dtd">'
    try:
        recs = parse_xml(kind, one_each(kind).replace("?><", f"?>{extra}<", 1))
    except INTERNAL as exc:
        pytest.fail(f"fallo interno {type(exc).__name__}")
    except Exception:
        return
    valid(recs)


BAD = {
    "empty": b"",
    "not_xml": b"esto no es xml",
    "binary": bytes(range(256)) * 50,
    "truncated": b'<?xml version="1.0"?><sdnList><sdnEntry><uid>1</uid><lastName>AB',
    "wrong_root": b"<?xml version='1.0'?><catalogo><libro>x</libro></catalogo>",
    "html": b"<html><body>403 Forbidden</body></html>",
    "json": b'{"error": "token"}',
    "bom_only": b"\xef\xbb\xbf",
    "deep": b"<a>" * 30000 + b"</a>" * 30000,
}


@pytest.mark.parametrize("label", list(BAD))
@pytest.mark.parametrize("kind", KINDS)
def test_malformed_or_wrong_root_is_clear_error_or_empty(kind: str, label: str) -> None:
    """F6b1-06: un fichero que no es la lista (p. ej. el 403 de la UE) falla con motivo o da 0."""
    try:
        recs = parse_xml(kind, BAD[label])
    except INTERNAL as exc:
        pytest.fail(f"{label}: fallo interno {type(exc).__name__}: {exc}")
    except Exception as exc:
        assert str(exc).strip(), "el error debe decir qué pasó"
        return
    assert recs == []


@pytest.mark.parametrize("kind", KINDS)
def test_empty_list_is_zero_records_or_clear_error(kind: str) -> None:
    """F6b1-23: lista sin entradas: 0 registros o error claro (no vaciar en falso)."""
    empty = {"ofac": ofac_xml([]), "un_sc": un_xml(), "eu_fsf": eu_xml([])}[kind]
    try:
        recs = parse_xml(kind, empty)
    except INTERNAL as exc:
        pytest.fail(f"fallo interno {type(exc).__name__}")
    except Exception as exc:
        assert str(exc).strip()
        return
    assert recs == []


@pytest.mark.parametrize("kind", KINDS)
def test_person_and_organization_kinds_are_separated(kind: str) -> None:
    """F6b1-23: individuos son `person`; entidades, `organization`; nunca al revés."""
    recs = parse_xml(kind, one_each(kind))
    by_kind = {r.kind for r in recs}
    assert by_kind == {"person", "organization"}
    assert [r.name for r in recs if r.kind == "organization"] and all(
        "Corp" in r.name for r in recs if r.kind == "organization"
    )


def test_ofac_vessels_and_aircraft_are_neither_person_nor_organization() -> None:
    """F6b1-23: barcos y aviones de la SDN no se cuelan como personas ni como empresas."""
    xml = ofac_xml(
        [
            ofac_entry(1, "BUQUE FICTICIO UNO", typ="Vessel"),
            ofac_entry(2, "AVION FICTICIO DOS", typ="Aircraft"),
            ofac_entry(3, "MISTERIO", typ="Cosa Rara"),
            ofac_entry(4, "SIN TIPO", typ=""),
        ]
    )
    recs = parse_xml("ofac", xml)
    assert not [r for r in recs if r.kind in ("person", "organization")]


def test_eu_unknown_subject_type_is_not_a_person() -> None:
    """F6b1-23: un `subjectType` desconocido no se trata como persona."""
    recs = parse_xml(
        "eu_fsf", eu_xml([eu_entity(1, "Cosa Rara", "alien"), eu_entity(2, "Sin Tipo", "")])
    )
    assert not [r for r in recs if r.kind == "person"]


def test_eu_entry_keeps_programme_and_publication_date() -> None:
    """F6b1-23: la salida lleva programa y fecha; de la UE hay `programme` y `publicationDate`."""
    (r,) = parse_xml("eu_fsf", eu_xml([eu_entity(7, "Ana Perez")]))
    blob = json.dumps(r.data)
    assert "TST" in blob
    assert "2014-01-01" in blob, f"fecha de publicación perdida: {r.data}"


def test_aliases_kept_deduplicated_and_bounded() -> None:
    """F6b1-23/F6b1-06: alias vacíos fuera, sin repetidos y como mucho 50."""
    akas = ["", "  ", "DUP NOMBRE", "DUP NOMBRE"] + [f"ALIAS NUMERO {i}" for i in range(200)]
    for kind, xml in (
        ("ofac", ofac_xml([ofac_entry(1, "PEREZ", "Ana", akas=akas)])),
        ("un_sc", un_xml(un_individual(1, "Ana", "Perez", akas))),
        ("eu_fsf", eu_xml([eu_entity(1, "Ana Perez", aliases=akas)])),
    ):
        recs = parse_xml(kind, xml)
        assert len(recs) == 1, kind
        al = recs[0].aliases
        assert len(al) <= 50, kind
        assert all(a.strip() for a in al), kind
        valid(recs)


@pytest.mark.parametrize("kind", KINDS)
def test_entries_without_name_are_skipped_not_invented(kind: str) -> None:
    """F6b1-06: una entrada sin nombre se descarta; no queda un registro vacío."""
    xml = {
        "ofac": ofac_xml(["<sdnEntry><uid>9</uid><sdnType>Entity</sdnType></sdnEntry>"]),
        "un_sc": un_xml("", "<ENTITY><DATAID>9</DATAID></ENTITY>"),
        "eu_fsf": eu_xml(
            ['<sanctionEntity logicalId="9"><subjectType code="person"/></sanctionEntity>']
        ),
    }[kind]
    try:
        recs = parse_xml(kind, xml)
    except INTERNAL as exc:
        pytest.fail(f"fallo interno {type(exc).__name__}")
    except Exception:
        return
    assert recs == []


NAMES = {
    "rtl": "شركة الاختبار",
    "emoji": "Corp \U0001f680 Ficticia",
    "mixed": "Corp Лтд 株式会社",
    "combining": "Café Nũez",
    "long": "A" * 5000,
    "quotes": "Corp \"Uno\" & <Dos> 'tres'",
    "zero_width": "Co​rp‍ Ficticia",
    "control": "Corp\u0085Ficticia",
}


@pytest.mark.parametrize("label", list(NAMES))
@pytest.mark.parametrize("kind", KINDS)
def test_extreme_names_never_produce_invalid_records(kind: str, label: str) -> None:
    """F6b1-06: nombres extremos: registros válidos (≤ 512, sin controles) o descartados."""
    xml = one_each(kind, person=f"Ana {NAMES[label]}", org=NAMES[label])
    try:
        recs = parse_xml(kind, xml)
    except INTERNAL as exc:
        pytest.fail(f"fallo interno {type(exc).__name__}")
    except Exception:
        return
    for r in recs:
        assert check_record(r) is None, (label, check_record(r))


DUPES = {
    "ofac": ofac_xml([ofac_entry(5, "UNO", "Ana"), ofac_entry(5, "DOS", "Eva")]),
    "un_sc": un_xml(un_individual(5, "Ana", "Uno") + un_individual(5, "Eva", "Dos")),
    "eu_fsf": eu_xml([eu_entity(5, "Ana Uno"), eu_entity(5, "Eva Dos")]),
}


@pytest.mark.parametrize("kind", KINDS)
def test_duplicate_uids_get_unique_keys(kind: str) -> None:
    """F6b1-07: dos entradas con el mismo uid no pisan la clave (o falla con motivo)."""
    try:
        recs = parse_xml(kind, DUPES[kind])
    except INTERNAL as exc:
        pytest.fail(f"fallo interno {type(exc).__name__}")
    except Exception as exc:
        assert str(exc).strip()
        return
    keys = [r.key for r in recs]
    assert len(keys) == len(set(keys)), f"{kind}: {keys}"


@pytest.mark.parametrize("kind", KINDS)
def test_hundred_thousand_entries_stream_without_silent_truncation(kind: str) -> None:
    """F6b1-06: 100 000 entradas se leen en tiempo razonable y ninguna se pierde sin avisar."""
    n = 100_000
    if kind == "ofac":
        xml = ofac_xml(ofac_entry(i, f"APELLIDO{i}", "Ana") for i in range(1, n + 1))
    elif kind == "un_sc":
        xml = un_xml("".join(un_individual(i, "Ana", f"Apellido{i}") for i in range(1, n + 1)))
    else:
        xml = eu_xml(eu_entity(i, f"Ana Apellido{i}") for i in range(1, n + 1))
    start = time.monotonic()
    try:
        recs = parse_xml(kind, xml)
    except Exception as exc:
        assert (
            "max" in str(exc).lower()
            or "límite" in str(exc).lower()
            or "demasiad" in str(exc).lower()
        )
        return
    assert time.monotonic() - start < 90
    assert len(recs) == n
    assert len({r.key for r in recs}) == n


def test_ofac_without_namespace_or_other_namespace() -> None:
    """F6b1-23: OFAC cambia de espacio de nombres entre ediciones: el analizador no se rompe."""
    entry = ofac_entry(1, "PEREZ", "Ana")
    for xml in (
        f"<?xml version='1.0'?><sdnList>{entry}</sdnList>",
        f"<?xml version='1.0'?><sdnList xmlns='urn:otro:espacio'>{entry}</sdnList>",
    ):
        try:
            recs = parse_xml("ofac", xml)
        except INTERNAL as exc:
            pytest.fail(f"fallo interno {type(exc).__name__}")
        except Exception as exc:
            assert str(exc).strip()
            recs = []
        assert len(recs) in (0, 1)
        valid(recs)
