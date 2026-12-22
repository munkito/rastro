"""Conjunto `registries.borme`: XML de provincia → registros (fixtures de varias provincias y años)."""
# ruff: noqa: E501, S311 - líneas de datos grabados (texto del BORME, JSON) y azar con semilla

import json
import random
from pathlib import Path
from xml.sax.saxutils import escape

import pytest
from registries_tests_helpers import FIXTURES, dataset_module

from rastro_sdk.datasets import DatasetRecordIn, check_record

A = dataset_module("borme_acts")
DIR = FIXTURES / "borme"
# (fichero, provincia, fecha, anuncios que dan registro)
CASES = [
    ("alava_2024.xml", "ARABA/ÁLAVA", "2024-01-02", 16),
    ("sevilla_2024.xml", "SEVILLA", "2024-01-02", 16),
    ("madrid_2018.xml", "MADRID", "2018-07-04", 14),
    ("barcelona_2018.xml", "BARCELONA", "2018-07-04", 10),
    ("barcelona_2021.xml", "BARCELONA", "2021-09-15", 11),
    ("valencia_2022.xml", "VALENCIA/VALÈNCIA", "2022-05-10", 15),
]
HEAD = (
    '<?xml version="1.0" encoding="UTF-8"?>\n<documento><metadatos>'
    "<identificador>BORME-A-2024-1-28</identificador><titulo>MADRID</titulo>"
    "<fecha_publicacion>20240102</fecha_publicacion>"
    "<url_pdf>https://www.boe.es/borme/dias/2024/01/02/pdfs/BORME-A-2024-1-28.pdf</url_pdf></metadatos>"
)


def records(*paths: Path) -> list[DatasetRecordIn]:
    return list(A.parse({f"https://www.boe.es/x/{p.name}": p for p in paths}, {}, "2024-01-02"))


def write(tmp_path: Path, text: str, name: str = "p.xml") -> Path:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def doc(*pairs: tuple[str, str]) -> str:
    ps = "".join(f'<p class="articulo">{a}</p><p class="parrafo">{b}</p>' for a, b in pairs)
    return f"{HEAD}<texto>{ps}</texto></documento>"


@pytest.mark.parametrize(("name", "province", "day", "count"), CASES)
def test_fixtures_dan_registros_validos(name: str, province: str, day: str, count: int) -> None:
    recs = records(DIR / name)
    assert len(recs) == count
    assert len({r.key for r in recs}) == count
    for r in recs:
        assert check_record(r) is None
        assert r.kind == "organization" and all(
            a != r.name and "." not in a.split()[-1] for a in r.aliases
        )
        assert r.data["province"] == province and r.data["date"] == day
        assert r.key.startswith(r.data["bulletin"] + "/")
        assert r.data["url"].startswith("https://www.boe.es/diario_borme/txt.php?id=BORME-A-")
        assert r.data["pdf"].startswith("https://www.boe.es/borme/dias/")
        assert r.data["acts"] and "truncated" not in r.data
        json.dumps(r.data, ensure_ascii=False)


def test_sigla_con_puntos_tiene_alias_sin_puntos() -> None:
    (rec,) = [r for r in records(DIR / "alava_2024.xml") if r.name == "GLOVEMASTER 2000, S.L."]
    assert rec.aliases == ("GLOVEMASTER 2000, SL",)


def test_cinco_provincias_y_tres_anios() -> None:
    recs = [r for name, *_ in CASES for r in records(DIR / name)]
    assert len({r.data["province"] for r in recs}) >= 5
    assert len({r.data["date"][:4] for r in recs}) >= 3


def find(recs: list[DatasetRecordIn], company: str) -> DatasetRecordIn:
    (found,) = [r for r in recs if r.name == company]
    return found


def test_registro_con_ceses_y_nombramientos_en_un_parrafo() -> None:
    rec = find(records(DIR / "alava_2024.xml"), "LANFAVI SA")
    assert rec.data["number"] == 111 and rec.key == "BORME-A-2024-1-01/111"
    assert [a["type"] for a in rec.data["acts"]] == ["cessation", "appointment", "other"]
    cese, nombramiento, otros = rec.data["acts"]
    assert len(cese["appointments"]) == 2 and len(nombramiento["appointments"]) == 1
    assert nombramiento["appointments"][0]["role"] == "Administrador único"
    assert otros["label"] == "Otros conceptos"
    assert rec.data["registry"] == {"sheet": "VI 4872", "inscription": "9", "date": "2023-12-20"}


def test_constitucion_con_administrador() -> None:
    rec = find(records(DIR / "alava_2024.xml"), "GLOVEMASTER 2000, S.L.")
    const, nom = rec.data["acts"]
    assert const["type"] == "constitution"
    assert (
        const["fields"]["start_date"] == "2023-10-25"
        and const["fields"]["capital"] == "3.000,00 EUR"
    )
    assert nom["appointments"][0]["kind"] == "person"


def test_persona_juridica_con_representante_en_fixture() -> None:
    rec = find(records(DIR / "madrid_2018.xml"), "TACRO PROPERTIES HOLDINGS SL")
    cese, nom, otros = rec.data["acts"]
    (old,) = cese["appointments"]
    assert (old["name"], old["kind"], old["role"]) == (
        "ROYAL METROPOLITAN ESPAÑA SA",
        "organization",
        "Administrador único",
    )
    assert old["represented_by"] and old["represented_by"] in {
        a["name"] for a in nom["appointments"]
    }
    assert [a["role"] for a in nom["appointments"]].count("Consejero") == 4
    assert otros["label"] == "Otros conceptos"


def test_todos_los_tipos_de_acto_aparecen() -> None:
    types = {a["type"] for name, *_ in CASES for r in records(DIR / name) for a in r.data["acts"]}
    assert types >= {
        "constitution", "appointment", "cessation", "reelection", "revocation",
        "appointment_cancellation", "other",
    }  # fmt: skip


def test_varios_ficheros_se_leen_en_orden_de_url() -> None:
    recs = list(
        A.parse(
            {
                "https://www.boe.es/b": DIR / "sevilla_2024.xml",
                "https://www.boe.es/a": DIR / "alava_2024.xml",
            },
            {},
            "2024-01-02",
        )
    )
    assert recs[0].data["province"] == "ARABA/ÁLAVA" and len(recs) == 32


def test_la_particion_y_los_settings_no_cambian_el_resultado() -> None:
    a = records(DIR / "madrid_2018.xml")
    b = list(A.parse({"u": DIR / "madrid_2018.xml"}, {"backfill_days": 5}, None))
    assert a == b


def test_clave_repetida_se_desambigua(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        doc(
            ("7 - ACME SL.", "Nombramientos. Auditor: A B."),
            ("7 - ACME SL.", "Nombramientos. Auditor: C D."),
        ),
    )
    assert [r.key for r in records(path)] == ["BORME-A-2024-1-28/7", "BORME-A-2024-1-28/7#2"]


# ----------------------------------------------------------------------------- estructura mala


@pytest.mark.parametrize(
    "text",
    [
        "",
        "   \n",
        "no es xml",
        "<html><body>Error 500</body></html>",
        "<documento>",
        '<?xml version="1.0"?><documento><texto></texto></documento>',
        '<?xml version="1.0"?><documento><metadatos><identificador>X</identificador></metadatos></documento>',
        '<!DOCTYPE d [<!ENTITY e "x">]><documento><metadatos/><texto>&e;</texto></documento>',
        '<!DOCTYPE d SYSTEM "http://evil.example/x.dtd"><documento><metadatos/><texto/></documento>',
        "<response><status><code>404</code></status></response>",
    ],
)
def test_estructura_ajena_es_error_no_registros_inventados(tmp_path: Path, text: str) -> None:
    with pytest.raises(A.BormeFormatError):
        records(write(tmp_path, text))


@pytest.mark.parametrize(
    "meta",
    [
        "<identificador>BORME-A-2024-1-28</identificador><fecha_publicacion>20241345</fecha_publicacion>",
        "<identificador>../../x</identificador><fecha_publicacion>20240102</fecha_publicacion>",
        "<fecha_publicacion>20240102</fecha_publicacion>",
    ],
)
def test_metadatos_invalidos_es_error(tmp_path: Path, meta: str) -> None:
    text = f'<documento><metadatos>{meta}</metadatos><texto><p class="articulo">1 - A SL.</p><p class="parrafo">Nombramientos. Auditor: A B.</p></texto></documento>'
    with pytest.raises(A.BormeFormatError):
        records(write(tmp_path, text))


def test_texto_sin_anuncios_no_inventa_nada(tmp_path: Path) -> None:
    assert records(write(tmp_path, f"{HEAD}<texto></texto></documento>")) == []


def test_anuncios_mal_formados_se_saltan(tmp_path: Path) -> None:
    text = (
        f"{HEAD}<texto>"
        '<p class="articulo">sin número</p><p class="parrafo">Nombramientos. Auditor: A B.</p>'
        '<p class="articulo">8 - SOLO TITULO SL.</p>'
        '<p class="articulo">9 - OTRO SL.</p><p class="parrafo"></p>'
        '<p class="parrafo">parrafo suelto sin título</p>'
        '<p class="otra">cosa</p>'
        '<p class="articulo">10 - BUENA SL.</p><p class="parrafo">Nombramientos. Auditor: LOPEZ ANA.</p>'
        "</texto></documento>"
    )
    recs = records(write(tmp_path, text))
    assert [r.name for r in recs] == ["BUENA SL"]


def test_xml_con_etiquetas_anidadas_y_entidades_normales(tmp_path: Path) -> None:
    text = doc(("11 - A &amp; B &lt;SL&gt;.", "Nombramientos. Auditor: <b>LOPEZ</b> ANA."))
    (rec,) = records(write(tmp_path, text))
    assert (
        rec.name == "A & B <SL>" and rec.data["acts"][0]["appointments"][0]["name"] == "LOPEZ ANA"
    )


# ----------------------------------------------------------------------------- tamaños


def test_anuncio_de_un_mebibyte(tmp_path: Path) -> None:
    body = (
        "Constitución. Objeto social: "
        + "ACTIVIDADES VARIAS. " * 55000
        + "Nombramientos. Adm. Unico: LOPEZ ANA."
    )
    assert len(body) > 1024 * 1024
    (rec,) = records(write(tmp_path, doc(("1 - GIGANTE SL.", body))))
    assert check_record(rec) is None and rec.data["truncated"] is True


def test_datos_que_no_caben_se_recortan_y_siguen_validos(tmp_path: Path) -> None:
    people = ";".join(f"APELLIDO{i} NOMBRE{i}" for i in range(190))
    other = " ".join(
        f"Ampliación de capital. Capital: {i},00 Euros. " + "x" * 900 for i in range(30)
    )
    body = f"Nombramientos. Consejero: {people}. Reelecciones. Consejero: {people}. {other}"
    (rec,) = records(write(tmp_path, doc(("2 - MUCHOS SL.", body))))
    assert check_record(rec) is None
    assert rec.data["truncated"] is True and rec.data["acts"]
    assert len(json.dumps(rec.data, ensure_ascii=False).encode()) <= 16 * 1024


def test_fit_none_si_ni_vaciando_cabe() -> None:
    assert A.fit({"acts": [], "x": "y" * 20000}) is None


# ----------------------------------------------------------------------------- ida y vuelta


def synthetic(n: int, seed: int) -> list[tuple[str, str]]:
    rnd = random.Random(seed)
    roles = [
        "Adm. Unico",
        "Consejero",
        "Apoderado",
        "Auditor",
        "Presidente",
        "Liquidador",
        "Cons.Del.Sol",
    ]
    heads = ["Nombramientos", "Ceses/Dimisiones", "Reelecciones", "Revocaciones"]
    letters = "ABCDEFGHIJKLMNÑOPQRSTUVWXYZÁÉÍÓÚÜ"

    def word() -> str:
        return "".join(rnd.choice(letters) for _ in range(rnd.randint(2, 9)))

    out = []
    for i in range(n):
        acts = []
        for _ in range(rnd.randint(1, 4)):
            items = ". ".join(
                f"{rnd.choice(roles)}: "
                + ";".join(f"{word()} {word()} {word()}" for _ in range(rnd.randint(1, 3)))
                for _ in range(rnd.randint(1, 3))
            )
            acts.append(f"{rnd.choice(heads)}. {items}.")
        if rnd.random() < 0.3:
            acts.append("Ampliación de capital. Capital: 10.000,00 Euros.")
        if rnd.random() < 0.1:
            acts.insert(
                0, "Constitución. Comienzo de operaciones: 1.02.23. Capital: 3.000,00 Euros."
            )
        company = f"{word()} {word()} {rnd.choice(['SL', 'SA', 'S.L.', 'SLU'])}."
        out.append(
            (
                f"{i + 1} - {company}",
                " ".join(acts) + " Datos registrales. T 1 , F 2, S 8, H M 3, I/A 1 (1.02.23).",
            )
        )
    return out


def test_ida_y_vuelta_de_mil_anuncios(tmp_path: Path) -> None:
    pairs = synthetic(1000, seed=7)
    text = doc(*[(escape(a), escape(b)) for a, b in pairs])
    recs = records(write(tmp_path, text))
    assert len(recs) == 1000
    for rec, (title, _) in zip(recs, pairs, strict=True):
        company = title.split(" - ", 1)[1]
        assert rec.name == company[:-1]  # el título acaba en «.» de frase; «S.L.» conserva el suyo
        assert check_record(rec) is None
        assert rec.data["registry"]["sheet"] == "M 3"
        assert rec.data["registry"]["date"] == "2023-02-01"
