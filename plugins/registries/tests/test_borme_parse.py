"""Analizador puro del texto de un anuncio del BORME: cada tipo de acto y los casos límite."""
# ruff: noqa: E501 - líneas de datos grabados (texto del BORME, JSON) y azar con semilla

from typing import Any

import pytest
from registries_tests_helpers import dataset_module

P = dataset_module("borme_parse")
REG = " Datos registrales. T 1778 , F 77, S 8, H VI 21537, I/A 13 ( 4.12.23)."


def parse(body: str, title: str = "102 - ANSOARAN SL.") -> Any:
    return P.parse_announcement(title, body + REG)


def roles(act: Any) -> list[tuple[str, str, str]]:
    return [(a.role_code, a.name, a.kind) for a in act.appointments]


# ---------------------------------------------------------------------------------- título


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("279265 - MACMAFER 2005 SL.", (279265, "MACMAFER 2005 SL")),
        ("1 - ACME S.L.", (1, "ACME S.L.")),
        ("55 - J. S. F. OIL & WATER SA.", (55, "J. S. F. OIL & WATER SA")),
        (
            "110 - CONTRASTA  SERVICIOS & X, SOCIEDAD LIMITADA.",
            (110, "CONTRASTA SERVICIOS & X, SOCIEDAD LIMITADA"),
        ),
        ("7 - ÑANDÚ ÁRBOLES, S.A.U.", (7, "ÑANDÚ ÁRBOLES, S.A.U.")),
    ],
)
def test_title(title: str, expected: tuple[int, str]) -> None:
    assert P.parse_title(title) == expected


@pytest.mark.parametrize(
    "bad", ["", "SIN NUMERO SL.", "12 -", "12 - ", "x - ACME", "- ACME", "9" * 12 + " - A"]
)
def test_title_invalid(bad: str) -> None:
    assert P.parse_title(bad) is None


def test_title_control_chars_and_length() -> None:
    num, name = P.parse_title("5 - A\x00B\x07C" + "X" * 700 + ".")
    assert "\x00" not in name and "\x07" not in name and len(name) <= 512 and num == 5


# ---------------------------------------------------------------------------------- actos


def test_nombramiento_simple() -> None:
    ann = parse("Nombramientos. Apoderado: GRAJALES SAENZ AMAIA.")
    assert ann.company == "ANSOARAN SL" and ann.number == 102
    (act,) = ann.acts
    assert (act.type, act.label) == ("appointment", "Nombramientos")
    assert roles(act) == [("Apoderado", "GRAJALES SAENZ AMAIA", "person")]
    assert act.appointments[0].role == "Apoderado"


def test_registry_data() -> None:
    ann = parse("Nombramientos. Apoderado: A B.")
    assert ann.registry == {"sheet": "VI 21537", "inscription": "13", "date": "2023-12-04"}


@pytest.mark.parametrize(
    ("tail", "date"),
    [("(21.04.06)", "2006-04-21"), ("(21.04.98)", "1998-04-21"), ("(1.2.2020)", "2020-02-01")],
)
def test_registry_dates(tail: str, date: str) -> None:
    ann = P.parse_announcement(
        "1 - X SL.",
        f"Nombramientos. Auditor: A B. Datos registrales. T 1, H M 404198, I/A 1 {tail}.",
    )
    assert ann.registry["date"] == date and ann.registry["sheet"] == "M 404198"


def test_registry_missing_or_malformed() -> None:
    ann = P.parse_announcement("1 - X SL.", "Nombramientos. Auditor: A B.")
    assert ann.registry == {}
    ann = P.parse_announcement(
        "1 - X SL.", "Nombramientos. Auditor: A B. Datos registrales. T x (31.02.99)."
    )
    assert ann.registry == {}  # fecha imposible: no se inventa


def test_varios_nombres_con_punto_y_coma() -> None:
    ann = parse(
        "Nombramientos. Adm. Solid.: CONTRASTA TEJADA MARIA ASUNCION;CONTRASTA TEJADA ANA-ELENA."
    )
    (act,) = ann.acts
    assert roles(act) == [
        ("Adm. Solid.", "CONTRASTA TEJADA MARIA ASUNCION", "person"),
        ("Adm. Solid.", "CONTRASTA TEJADA ANA-ELENA", "person"),
    ]
    assert act.appointments[0].role == "Administrador solidario"


def test_ceses_y_nombramientos_en_un_parrafo() -> None:
    ann = parse(
        "Ceses/Dimisiones. Adm. Solid.: EGUINOA LOPEZ DE URALDE FRANCISCO;EGUINOA LOPEZ DE URALDE EUGENIO. "
        "Nombramientos. Adm. Unico: EGUINOA LOPEZ DE URALDE FRANCISCO. Otros conceptos: Cambio del Organo de "
        "Administración: Administradores solidarios a Administrador único. Se modifican los artículos 7º y 9º."
    )
    cese, nombramiento, otros = ann.acts
    assert (cese.type, cese.label) == ("cessation", "Ceses/Dimisiones")
    assert [a.name for a in cese.appointments] == [
        "EGUINOA LOPEZ DE URALDE FRANCISCO",
        "EGUINOA LOPEZ DE URALDE EUGENIO",
    ]
    assert nombramiento.type == "appointment"
    assert roles(nombramiento) == [("Adm. Unico", "EGUINOA LOPEZ DE URALDE FRANCISCO", "person")]
    assert (otros.type, otros.label) == ("other", "Otros conceptos")
    assert otros.text.startswith("Cambio del Organo de Administración: Administradores solidarios")
    assert "Se modifican" in otros.text and not otros.appointments


def test_cargos_compuestos_en_el_mismo_acto() -> None:
    ann = parse(
        "Nombramientos. Consejero: KANAHUATI CASTAÑO BERNARDO;GEYER EDGAR WERNER. Presidente: KANAHUATI CASTAÑO BERNARDO. "
        "Secretario: GEYER EDGAR WERNER."
    )
    (act,) = ann.acts
    assert roles(act) == [
        ("Consejero", "KANAHUATI CASTAÑO BERNARDO", "person"),
        ("Consejero", "GEYER EDGAR WERNER", "person"),
        ("Presidente", "KANAHUATI CASTAÑO BERNARDO", "person"),
        ("Secretario", "GEYER EDGAR WERNER", "person"),
    ]


def test_persona_juridica_con_representante() -> None:
    ann = parse(
        "Ceses/Dimisiones. Adm. Unico: INMUEBLES VEHICULOS Y ACCESORIOS SL. Representan: COSMEN MENENDEZ JOSE. "
        "Nombramientos. Adm. Unico: REPRESENTACIONES Y PROYECTOS ABASCAL 59 SL. Representan: ALVAREZ DIEZ FRANCISCO JAVIER. "
        "Cambio de domicilio social. C/ JOSE ABASCAL 59 8º - DERECHA (MADRID)."
    )
    cese, nombramiento, domicilio = ann.acts
    (a,) = cese.appointments
    assert (a.name, a.kind, a.represented_by) == (
        "INMUEBLES VEHICULOS Y ACCESORIOS SL",
        "organization",
        "COSMEN MENENDEZ JOSE",
    )
    (b,) = nombramiento.appointments
    assert (b.name, b.kind, b.represented_by) == (
        "REPRESENTACIONES Y PROYECTOS ABASCAL 59 SL",
        "organization",
        "ALVAREZ DIEZ FRANCISCO JAVIER",
    )
    assert (domicilio.type, domicilio.label) == ("other", "Cambio de domicilio social")
    assert "ABASCAL 59" in domicilio.text


@pytest.mark.parametrize(
    ("name", "kind"),
    [
        ("GRANT THORNTON SLP (EXTINGUIDA)", "organization"),
        ("INTERTRUST (SPAIN) SL", "organization"),
        ("JSF HIDRAULICA S.L.", "organization"),
        ("ACME, S.A.U.", "organization"),
        ("IÑURRIETA AUDITORES Y CONSULTORES S.L.P.", "organization"),
        ("FOO GMBH", "organization"),
        ("BAR HOLDINGS LIMITED", "organization"),
        ("ALGO SOCIEDAD ANONIMA", "organization"),
        ("DE LOS LLANOS PUERTO RUIZ MARIA", "person"),
        ("MUÑIZ MURCIA PILAR", "person"),
        ("O'BRIEN SEAN", "person"),
        ("SA PORTA JOAN", "person"),  # «SA» al principio es partícula, no forma jurídica
        ("DE ANDRES MONTALVO NAVARRO ALEJANDRO", "person"),
    ],
)
def test_person_or_organization(name: str, kind: str) -> None:
    ann = parse(f"Nombramientos. Auditor: {name}.")
    (appointment,) = ann.acts[0].appointments
    assert appointment.kind == kind
    assert appointment.name == name


def test_reelecciones_y_revocaciones() -> None:
    ann = parse(
        "Reelecciones. Auditor: GRANT THORNTON SLP (EXTINGUIDA). Con.Ind.: GARCIA CASTRO MARA. "
        "Revocaciones. Apo.Man.Soli: LETZGUS VOLKER."
    )
    ree, rev = ann.acts
    assert (ree.type, rev.type) == ("reelection", "revocation")
    assert roles(ree) == [
        ("Auditor", "GRANT THORNTON SLP (EXTINGUIDA)", "organization"),
        ("Con.Ind.", "GARCIA CASTRO MARA", "person"),
    ]
    assert rev.appointments[0].role == "Apoderado mancomunado solidario"


def test_cancelacion_de_oficio_y_dimisiones_sueltas() -> None:
    ann = parse(
        "Cancelaciones de oficio de nombramientos. Apoderado: A B. Dimisiones. Consejero: C D."
    )
    assert [a.type for a in ann.acts] == ["appointment_cancellation", "resignation"]


def test_constitucion() -> None:
    ann = parse(
        "Constitución. Comienzo de operaciones: 25.10.23. Objeto social: Las actividades de bar y restaurante. "
        "Domicilio: C/ AVENIDA PRAGA, NUMERO 22 BAJO. C.P. 01003. (VITORIA-GASTEIZ). Capital: 3.000,00 Euros. "
        "Nombramientos. Adm. Unico: GARCIA ROMAN JORGE."
    )
    const, nom = ann.acts
    assert const.type == "constitution"
    assert const.fields == {
        "start_date": "2023-10-25",
        "capital": "3.000,00 EUR",
        "domicile": "C/ AVENIDA PRAGA, NUMERO 22 BAJO. C.P. 01003. (VITORIA-GASTEIZ)",
    }
    assert roles(nom) == [("Adm. Unico", "GARCIA ROMAN JORGE", "person")]


def test_constitucion_con_capital_suscrito_y_socio_unico() -> None:
    ann = parse(
        "Constitución. Comienzo de operaciones: 13.06.18. Objeto social: X. Domicilio: C/ MURILLO 7 (POZUELO). "
        "Capital suscrito: 120.000,00 Euros. Desembolsado: 120.000,00 Euros. Declaración de unipersonalidad. "
        "Socio único: JSF HIDRAULICA SL. Nombramientos. Adm. Unico: JSF HIDRAULICA SL. Representan: SANCHEZ FERNANDEZ JESUS."
    )
    const, uni, nom = ann.acts
    assert const.fields["capital"] == "120.000,00 EUR"
    assert (uni.type, uni.label) == ("other", "Declaración de unipersonalidad")
    assert uni.text == "Socio único: JSF HIDRAULICA SL."
    assert nom.appointments[0].represented_by == "SANCHEZ FERNANDEZ JESUS"


@pytest.mark.parametrize(
    ("body", "label"),
    [
        (
            "Ampliación de capital. Capital: 101.134,00 Euros. Resultante Suscrito: 104.140,00 Euros.",
            "Ampliación de capital",
        ),
        ("Reducción de capital. Importe reducción: 100,00 Euros.", "Reducción de capital"),
        (
            "Modificaciones estatutarias. Artículo de los estatutos: 6. Capital social.-.",
            "Modificaciones estatutarias",
        ),
        ("Fusión por absorción. Sociedades absorbidas: ACME SL.", "Fusión por absorción"),
        (
            "Auto de declaración de concurso. Juzgado: Mercantil 2.",
            "Auto de declaración de concurso",
        ),
        ("Fe de erratas: SE OMITIO POR ERROR LA INSCRIPCION 1ª.", "Fe de erratas"),
        ("Cambio de objeto social. Objeto social: Comercio.", "Cambio de objeto social"),
    ],
)
def test_otros_actos_se_guardan_como_texto(body: str, label: str) -> None:
    (act,) = parse(body).acts
    assert (act.type, act.label) == ("other", label)
    assert act.text and not act.appointments


def test_texto_desconocido_queda_como_other_sin_inventar() -> None:
    (act,) = parse(
        "Procedimiento concursal 823/2021. Juzgado: Mercantil nº 1. Juez: PEREZ GOMEZ ANA."
    ).acts
    assert (act.type, act.label) == ("other", "")
    assert not act.appointments and "PEREZ GOMEZ ANA" in act.text


def test_etiqueta_desconocida_no_se_toma_por_cargo_si_no_son_nombres() -> None:
    ann = parse("Nombramientos. Adm. Unico: LOPEZ ANA. Domicilio: C/ MAYOR 3, 2º (MADRID).")
    nom, rest = ann.acts
    assert roles(nom) == [("Adm. Unico", "LOPEZ ANA", "person")]
    assert rest.type == "other" and "C/ MAYOR 3" in rest.text and not rest.appointments


def test_cargo_desconocido_en_mayusculas_se_conserva() -> None:
    (act,) = parse("Nombramientos. Rep.Estable: LOPEZ ANA.").acts
    assert act.appointments[0].role == "Rep.Estable" == act.appointments[0].role_code


@pytest.mark.parametrize(
    "code",
    [
        "ADM.UNICO",
        "Adm. Unico",
        "adm.unico",
        "LiqUnico",
        "APODERAD.SOL",
        "Cons.Del.Sol",
        "SecreNoConsj",
    ],
)
def test_cargos_con_distinta_grafia(code: str) -> None:
    (act,) = parse(f"Nombramientos. {code}: LOPEZ ANA.").acts
    assert act.appointments[0].role_code == code
    assert act.appointments[0].role not in (code, "")  # se expande a su nombre completo


def test_cargo_con_barra() -> None:
    (act,) = parse("Nombramientos. APOD.SOL/MAN: GARCIA NIETO BORJA;MORAN REY FRANCISCO.").acts
    assert [a.role for a in act.appointments] == ["Apoderado solidario o mancomunado"] * 2


def test_cargo_con_numero_art_143_rrm() -> None:
    (act,) = parse(
        "Revocaciones. REPR.143 RRM: LOPEZ ANA. ADM.SOLIDAR.: GIRA S XXI RECUPERACIONES SL."
    ).acts
    assert [(a.role, a.kind) for a in act.appointments] == [
        ("Representante (art. 143 RRM)", "person"),
        ("Administrador solidario", "organization"),
    ]


def test_situacion_concursal_es_texto() -> None:
    (act,) = parse(
        "Situación concursal. Procedimiento concursal 132/2018. FIRME: Si, Fecha de resolución 27/02/2018."
    ).acts
    assert (act.type, act.label) == ("other", "Situación concursal") and not act.appointments


def test_nombre_con_abreviaturas_y_numeros() -> None:
    ann = parse("Nombramientos. Adm. Unico: J. S. F. OIL & WATER SA. Representan: LOPEZ ANA.")
    a = ann.acts[0].appointments[0]
    assert (a.name, a.kind, a.represented_by) == (
        "J. S. F. OIL & WATER SA",
        "organization",
        "LOPEZ ANA",
    )


# ---------------------------------------------------------------------------------- malformados


@pytest.mark.parametrize(
    "body",
    [
        "",
        "   ",
        "Nombramientos.",
        "Nombramientos. ",
        "Nombramientos. Adm. Unico:",
        "Nombramientos. Adm. Unico: .",
        "Nombramientos. Adm. Unico: ;;; .",
    ],
)
def test_sin_actos_utiles(body: str) -> None:
    ann = P.parse_announcement("1 - X SL.", body)
    assert ann is None or all(not a.appointments for a in ann.acts if a.type != "other")
    if ann is not None:
        assert all(a.type == "other" or a.appointments for a in ann.acts)


def test_representan_sin_cargo_previo_se_ignora() -> None:
    ann = parse("Nombramientos. Representan: LOPEZ ANA. Apoderado: GOMEZ LUIS.")
    assert roles(ann.acts[0]) == [("Apoderado", "GOMEZ LUIS", "person")]


def test_titulo_invalido_da_none() -> None:
    assert P.parse_announcement("sin numero", "Nombramientos. Auditor: A B.") is None


def test_texto_con_acentos_y_unicode() -> None:
    ann = parse(
        "Nombramientos. Consejero: NÚÑEZ DE LA PEÑA JOSÉ MARÍA;ÅSTRÖM ÖRJAN;MÜLLER-LÜDENSCHEID HANS."
    )
    assert [a.name for a in ann.acts[0].appointments] == [
        "NÚÑEZ DE LA PEÑA JOSÉ MARÍA",
        "ÅSTRÖM ÖRJAN",
        "MÜLLER-LÜDENSCHEID HANS",
    ]


def test_texto_truncado_a_mitad() -> None:
    ann = parse("Nombramientos. Consejero: LOPEZ ANA;GOMEZ LU")
    assert [a.name for a in ann.acts[0].appointments] == ["LOPEZ ANA", "GOMEZ LU"]


def test_anuncio_de_un_mebibyte_no_revienta_ni_tarda() -> None:
    big = "Objeto social: " + "ACTIVIDADES DE CONSTRUCCION. " * 40000
    ann = P.parse_announcement(
        "1 - X SL.", "Constitución. " + big + " Nombramientos. Adm. Unico: LOPEZ ANA." + REG
    )
    assert ann is not None and ann.truncated is True
    assert all(len(a.text) <= 1000 for a in ann.acts)


def test_un_millon_de_nombres_en_un_acto_tiene_tope() -> None:
    body = "Nombramientos. Consejero: " + ";".join(f"APELLIDO NOMBRE{i}" for i in range(5000)) + "."
    (act,) = parse(body).acts
    assert len(act.appointments) == P.MAX_APPOINTMENTS_PER_ACT


def test_texto_largo_de_other_se_corta() -> None:
    (act,) = parse("Ampliación de capital. " + "x" * 5000).acts
    assert len(act.text) == 1000


def test_to_dict_es_json() -> None:
    import json

    ann = parse(
        "Constitución. Comienzo de operaciones: 25.10.23. Nombramientos. Adm. Unico: LOPEZ ANA."
    )
    data = ann.to_dict()
    assert json.loads(json.dumps(data, ensure_ascii=False)) == data
    assert data["acts"][1]["appointments"][0] == {
        "role": "Administrador único",
        "code": "Adm. Unico",
        "name": "LOPEZ ANA",
        "kind": "person",
    }


@pytest.mark.parametrize(
    ("raw", "squashed"),
    [
        ("ACME S.L.", "ACME SL"),
        ("ACME, S.A.U.", "ACME, SAU"),
        ("J. S. F. OIL & WATER SA", "J. S. F. OIL & WATER SA"),  # iniciales sueltas: no son siglas
        ("R.S. AUDITORA SLP", "RS AUDITORA SLP"),
        ("Página www.acme.es", "Página www.acme.es"),
        ("A.B.C.D.", "ABCD"),
        ("", ""),
    ],
)
def test_squash_dots(raw: str, squashed: str) -> None:
    assert P.squash_dots(raw) == squashed
