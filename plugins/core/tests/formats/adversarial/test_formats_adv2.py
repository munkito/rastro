"""Adversariales de GraphML, `.mtgx`, tablas (CSV/XLSX), mapeos y la ida y vuelta CSV (F4a-02..06; PLAN §1.4/§1.5).

Requisito atacado: XML con DTD/entidades en cualquier importador, mapeos inválidos, fórmulas en CSV y basura
aleatoria: siempre `FormatError`, nunca otra excepción ni memoria agotada.
"""

import csv
import io
import random
import re
from pathlib import Path

import pytest
from adv_formats_helpers import (
    MB,
    FormatError,
    assert_consistent,
    base_graph,
    bounded,
    only_format_error,
    parse,
    preview,
    rastro_bytes,
    rehash,
    spec,
    unzip,
    zip_of,
)  # fmt: skip

FIX = Path(__file__).resolve().parents[1] / "fixtures"
MALTEGO = (FIX / "maltego_like.graphml").read_bytes()
GRAPHML = spec("exp:core.graphml").write(base_graph())
MAP = {"header": True, "columns": [{"index": 0, "role": "entity", "type_id": "rastro.Domain"}, {"index": 1, "role": "property", "of": 0, "name": "ip"}], "links": []}  # fmt: skip
CSV = b"dominio,ip,otro\nex.com,1.1.1.1,z\nb.org,2.2.2.2,y\n"

DTD = b"<!DOCTYPE g [<!ENTITY e SYSTEM 'file:///etc/passwd'>]>"
LAUGHS = b"<!DOCTYPE g [<!ENTITY a 'lol'>" + b"".join(b"<!ENTITY %c '%s'>" % (b"bcdefghij"[i : i + 1], b"&%s;" % b"abcdefghi"[i : i + 1] * 10) for i in range(9)) + b"]>"  # fmt: skip


def inject(xml: bytes, payload: bytes) -> bytes:
    i = xml.index(b"?>") + 2 if xml.startswith(b"<?xml") else 0
    return xml[:i] + payload + xml[i:]


# ------------------------------------------------------------------------------------------ XML / GraphML


@pytest.mark.parametrize(
    "payload",
    [
        DTD,
        LAUGHS,
        b"<!DOCTYPE g SYSTEM 'http://127.0.0.1:1/x'>",
        b"<!DOCTYPE g [<!ENTITY % p SYSTEM 'http://127.0.0.1:1/p'>%p;]>",
    ],
)
def test_graphml_dtd_entidades_rechazados(payload: bytes) -> None:
    with bounded(max_mb=200, max_s=10), pytest.raises(FormatError) as ei:
        parse("core.graphml", inject(GRAPHML, payload) + b"", "a.graphml")
    assert ei.value.code == "xml_forbidden"


@pytest.mark.parametrize("enc", ["utf-16", "utf-32"])
def test_graphml_utf16_con_dtd(enc: str) -> None:
    txt = GRAPHML.decode().replace("<graphml", "<!DOCTYPE g [<!ENTITY e 'v'>]><graphml", 1)
    with pytest.raises(FormatError):
        parse("core.graphml", txt.encode(enc), "a.graphml")


def test_graphml_xml_muy_profundo_y_atributos_gigantes() -> None:
    n = 50_000
    deep = b'<graphml xmlns="http://graphml.graphdrawing.org/xmlns"><graph edgedefault="directed">' + b"<node id='a'>" * n + b"</node>" * n + b"</graph></graphml>"  # fmt: skip
    big = GRAPHML.replace(b"<node ", b'<node zz="' + b"x" * (20 * MB) + b'" ', 1)
    for data in (deep, big):
        with bounded(max_mb=500, max_s=30):
            only_format_error(parse, "core.graphml", data, "a.graphml")


def test_graphml_valido_roundtrip() -> None:
    pg = parse("core.graphml", GRAPHML, "a.graphml")
    assert [e.value for e in pg.entities] == ["a.com", "b.com"]
    assert_consistent(pg)


@pytest.mark.parametrize("fx", ["gephi.graphml", "yed.graphml"])
def test_graphml_ficheros_reales_validos(fx: str) -> None:
    assert_consistent(parse("core.graphml", (FIX / fx).read_bytes(), fx))


def test_graphml_nodos_ids_duplicados_enlaces_colgantes_y_numeros_raros() -> None:
    head = b'<?xml version="1.0"?><graphml xmlns="http://graphml.graphdrawing.org/xmlns"><key id="x" for="node" attr.name="x" attr.type="double"/><key id="t" for="node" attr.name="type" attr.type="string"/><graph edgedefault="directed">'  # fmt: skip
    cases = [
        b'<node id="a"/><node id="a"/>',
        b'<node id="a"/><edge source="a" target="zz"/>',
        b'<node id="a"/><edge source="a"/>',
        b'<edge source="q" target="r"/>',
        b'<node/>',
        b'<node id="a"><data key="x">nan</data></node>',
        b'<node id="a"><data key="x">inf</data></node>',
        b'<node id="a"><data key="x">1e999</data></node>',
        b'<node id="a"><data key="x">abc</data></node>',
        b'<node id="a"><data key="t">../../x</data></node>',
        b'<node id="a"><data key="t">%s</data></node>' % (b"T" * 100_000),
        b'<node id="a"><data key="nokey">v</data></node>',
        b'<node id="a"><data>sin clave</data></node>',
        b'<node id="a"><data key="x">1</data><data key="x">2</data></node>',
        b'<node id="a"><graph><node id="b"/></graph></node>',
    ]  # fmt: skip
    for c in cases:
        pg = only_format_error(parse, "core.graphml", head + c + b"</graph></graphml>", "a.graphml")
        if pg is not None:
            assert_consistent(pg)


def test_graphml_no_es_graphml() -> None:
    for d in (b"", b"<html/>", b"<graphml/>", b"\x00" * 50, b"<graphml><graph/></graphml>"):
        only_format_error(parse, "core.graphml", d, "a.graphml")


def test_graphml_exportar_valores_con_caracteres_invalidos_en_xml() -> None:
    ents = base_graph().entities
    bad = [{**ents[0], "value": "a\x00b\x0bc￾", "note": "\x01\x02", "properties": {"k\x00": "v\x1f", "ok": "\ud800"[:0]}}, ents[1]]  # fmt: skip
    try:
        out = spec("exp:core.graphml").write(base_graph(entities=bad))
    except FormatError:
        return
    from rastro_sdk.safe_io import parse_xml

    parse_xml(out)  # el XML producido debe ser legible


# ---------------------------------------------------------------------------------------------- .mtgx


def mtgx(inner: bytes = MALTEGO, name: str = "Graphs/G.graphml") -> bytes:
    return zip_of({name: inner})


def test_mtgx_valido_y_preview() -> None:
    p = preview("core.mtgx", mtgx(), "a.mtgx")
    assert "maltego.Domain" in p.types_found
    assert_consistent(parse("core.mtgx", mtgx(), "a.mtgx", {"types": p.suggested["types"]}))


@pytest.mark.parametrize("payload", [DTD, LAUGHS])
def test_mtgx_dtd_en_el_graphml_interno(payload: bytes) -> None:
    for fn in (
        lambda d: parse("core.mtgx", d, "a.mtgx", {"types": {}}),
        lambda d: preview("core.mtgx", d, "a.mtgx"),
    ):
        with bounded(max_mb=200, max_s=10), pytest.raises(FormatError) as ei:
            fn(mtgx(inject(MALTEGO, payload)))
        assert ei.value.code == "xml_forbidden"


@pytest.mark.parametrize(
    "name", ["../G.graphml", "/etc/G.graphml", "Graphs\\..\\x.graphml", "Graphs/../../x.graphml"]
)
def test_mtgx_rutas_peligrosas(name: str) -> None:
    with pytest.raises(FormatError):
        parse("core.mtgx", mtgx(name=name), "a.mtgx", {"types": {}})


def test_mtgx_sin_graphml_y_con_basura() -> None:
    for d in (zip_of({}), zip_of({"x.txt": b"hola"}), b"", b"PK", mtgx(b"no xml")):
        with pytest.raises(FormatError):
            parse("core.mtgx", d, "a.mtgx", {"types": {}})


def test_mtgx_bomba_y_mil_ficheros() -> None:
    from zipfile import ZIP_DEFLATED, ZipFile

    buf = io.BytesIO()
    with ZipFile(buf, "w", ZIP_DEFLATED) as zf, zf.open("Graphs/G.graphml", "w") as f:
        for _ in range(250):
            f.write(b"\0" * MB)
    with bounded(max_s=30), pytest.raises(FormatError) as ei:
        parse("core.mtgx", buf.getvalue(), "a.mtgx", {"types": {}})
    assert ei.value.code == "zip_bomb"
    many = zip_of({f"Graphs/g{i}.graphml": b"" for i in range(10_001)})
    with pytest.raises(FormatError):
        parse("core.mtgx", many, "a.mtgx", {"types": {}})


@pytest.mark.parametrize("mapping", [None, [], "x", 5, {}, {"types": None}, {"types": []}, {"types": "x"}, {"types": {"maltego.Domain": 5}}, {"types": {"maltego.Domain": ["x"]}}, {"types": {"maltego.Domain": "../../x"}}, {"types": {"maltego.Domain": "x" * 100_000}}, {"types": {5: "rastro.Domain"}}])  # fmt: skip
def test_mtgx_mapeo_raro(mapping) -> None:
    pg = only_format_error(parse, "core.mtgx", mtgx(), "a.mtgx", mapping)
    if pg is not None:
        assert_consistent(pg)


# ----------------------------------------------------------------------------------------- tablas / mapeo


def test_tabla_mapeo_valido() -> None:
    pg = parse("core.table", CSV, "a.csv", MAP)
    assert [e.value for e in pg.entities] == ["ex.com", "b.org"] and pg.entities[0].properties == {
        "ip": "1.1.1.1"
    }


def col(i, role="entity", **k):
    return {
        "index": i,
        "role": role,
        **({"type_id": "rastro.Domain"} if role == "entity" else {}),
        **k,
    }


STRICT = {
    "indice_negativo": {**MAP, "columns": [col(-1)]},
    "indice_bool": {**MAP, "columns": [col(True)]},
    "indice_str": {**MAP, "columns": [col("0")]},
    "indice_float": {**MAP, "columns": [col(0.0)]},
    "indice_none": {**MAP, "columns": [col(None)]},
    "indice_gigante": {**MAP, "columns": [col(10**30)]},
    "columna_repetida": {**MAP, "columns": [col(0), col(0)]},
    "columna_repetida_distinto_rol": {**MAP, "columns": [col(0), col(0, "ignore")]},
    "propiedad_de_si_misma": {**MAP, "columns": [col(0), col(1, "property", of=1, name="p")]},
    "propiedad_de_bool": {**MAP, "columns": [col(0), col(1, "property", of=True, name="p")]},
    "propiedad_de_negativo": {**MAP, "columns": [col(0), col(1, "property", of=-1, name="p")]},
    "propiedad_de_inexistente": {**MAP, "columns": [col(0), col(1, "property", of=7, name="p")]},
    "propiedad_de_columna_ignorada": {**MAP, "columns": [col(0, "ignore"), col(1, "property", of=0, name="p")]},
    "propiedad_de_propiedad": {**MAP, "columns": [col(0), col(1, "property", of=0, name="p"), col(2, "property", of=1, name="q")]},
    "propiedad_sin_nombre": {**MAP, "columns": [col(0), col(1, "property", of=0)]},
    "propiedad_nombre_no_texto": {**MAP, "columns": [col(0), col(1, "property", of=0, name=5)]},
    "rol_desconocido": {**MAP, "columns": [col(0, "admin")]},
    "rol_ausente": {**MAP, "columns": [{"index": 0}]},
    "entidad_sin_tipo": {**MAP, "columns": [{"index": 0, "role": "entity"}]},
    "tipo_no_texto": {**MAP, "columns": [{"index": 0, "role": "entity", "type_id": ["x"]}]},
    "columna_no_dict": {**MAP, "columns": [5]},
    "columnas_no_lista": {**MAP, "columns": {"0": col(0)}},
    "columnas_str": {**MAP, "columns": "0"},
    "enlace_a_columna_ignorada": {**MAP, "columns": [col(0), col(1, "ignore")], "links": [{"source": 0, "target": 1, "label": "x"}]},
    "enlace_a_propiedad": {**MAP, "columns": [col(0), col(1, "property", of=0, name="p")], "links": [{"source": 0, "target": 1, "label": "x"}]},
    "enlace_a_columna_inexistente": {**MAP, "columns": [col(0)], "links": [{"source": 0, "target": 9, "label": "x"}]},
    "enlace_negativo": {**MAP, "columns": [col(0), col(1)], "links": [{"source": -1, "target": 0, "label": "x"}]},
    "enlace_bool": {**MAP, "columns": [col(0), col(1)], "links": [{"source": True, "target": 0, "label": "x"}]},
    "enlace_str": {**MAP, "columns": [col(0), col(1)], "links": [{"source": "0", "target": "1", "label": "x"}]},
    "enlace_sin_target": {**MAP, "columns": [col(0), col(1)], "links": [{"source": 0, "label": "x"}]},
    "enlace_no_dict": {**MAP, "columns": [col(0), col(1)], "links": [7]},
    "enlaces_no_lista": {**MAP, "links": {"a": 1}},
    "enlaces_str": {**MAP, "links": "x"},
    "enlace_etiqueta_no_texto": {**MAP, "columns": [col(0), col(1)], "links": [{"source": 0, "target": 1, "label": {"a": 1}}]},
    "header_texto": {**MAP, "header": "si"},
}  # fmt: skip


@pytest.mark.parametrize("name", sorted(STRICT))
def test_tabla_mapeo_invalido_da_formaterror(name: str) -> None:
    with pytest.raises(FormatError):
        parse("core.table", CSV, "a.csv", STRICT[name])


@pytest.mark.parametrize("mapping", [None, [], "x", 5, 1.5, True, b"x", set(), ("a",), [MAP]])
def test_tabla_mapeo_no_dict(mapping) -> None:
    with pytest.raises(FormatError):
        parse("core.table", CSV, "a.csv", mapping)


def test_tabla_mapeo_vacio_y_sin_entidades() -> None:
    for m in ({}, {**MAP, "columns": []}, {**MAP, "columns": [col(0, "ignore")]}):
        pg = only_format_error(parse, "core.table", CSV, "a.csv", m)
        if pg is not None:
            assert pg.entities == []


def test_tabla_enlace_de_una_columna_consigo_misma_y_mapeo_gigante() -> None:
    m = {**MAP, "columns": [col(0), col(1)], "links": [{"source": 0, "target": 0, "label": "x"}]}
    pg = only_format_error(parse, "core.table", CSV, "a.csv", m)
    if pg is not None:
        assert_consistent(pg)
    big = {
        **MAP,
        "columns": [col(0), col(1)],
        "links": [{"source": 0, "target": 1, "label": "l"}] * 200_000,
    }
    with bounded(max_mb=300, max_s=30):
        pg = only_format_error(parse, "core.table", CSV, "a.csv", big)
    if pg is not None:
        assert_consistent(pg)


def test_tabla_indice_fuera_de_rango_por_filas_cortas() -> None:
    pg = only_format_error(
        parse,
        "core.table",
        b"a,b\n1\n2,3,4,5\n\n",
        "a.csv",
        {**MAP, "columns": [col(0), col(1, "property", of=0, name="p")]},
    )
    if pg is not None:
        assert_consistent(pg)


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"a",
        b"a,b\n",
        b"\x00\x00\x00",
        b"a,b\n" + b'"' * 1000,
        "a;b\nñ;é\n".encode("latin-1"),
        b"\xef\xbb\xbfa,b\n1,2\n",
    ],
)
def test_tabla_csv_raros(data: bytes) -> None:
    only_format_error(parse, "core.table", data, "a.csv", MAP)
    only_format_error(preview, "core.table", data, "a.csv")


def test_tabla_limites_del_asistente() -> None:
    with pytest.raises(FormatError) as ei:
        preview("core.table", (",".join(f"c{i}" for i in range(1001)) + "\n").encode(), "a.csv")
    assert ei.value.code == "too_many_columns"
    with pytest.raises(FormatError):
        parse("core.table", b"a\n" + b"x" * 32769 + b"\n", "a.csv", {**MAP, "columns": [col(0)]})
    with pytest.raises(FormatError):
        parse("core.table", b"v\n" * 200_001, "a.csv", {**MAP, "columns": [col(0)]})
    p = preview("core.table", b"v\n" * 300_000, "a.csv")
    assert len(p.rows) <= 20


def xlsx(rows, extra=None) -> bytes:
    openpyxl = pytest.importorskip("openpyxl")
    wb = openpyxl.Workbook()
    for r in rows:
        wb.active.append(r)
    for n, rs in (extra or {}).items():
        for r in rs:
            wb.create_sheet(n).append(r)
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()


@pytest.mark.parametrize(
    "member",
    [
        "xl/worksheets/sheet1.xml",
        "xl/workbook.xml",
        "xl/styles.xml",
        "[Content_Types].xml",
        "docProps/app.xml",
    ],
)
@pytest.mark.parametrize("payload", [DTD, LAUGHS])
def test_xlsx_dtd_via_importador(member: str, payload: bytes) -> None:
    data = unzip(xlsx([["a", "b"], ["x", "y"]]))
    if member not in data:
        pytest.skip("no existe")
    data[member] = inject(data[member], payload)
    z = zip_of(data)
    for fn in (
        lambda: parse("core.table", z, "a.xlsx", MAP),
        lambda: preview("core.table", z, "a.xlsx"),
    ):
        with bounded(max_mb=200, max_s=15), pytest.raises(FormatError) as ei:
            fn()
        assert ei.value.code in {"xml_forbidden", "xlsx_invalid"}


def test_xlsx_formulas_hojas_y_sin_hojas() -> None:
    openpyxl = pytest.importorskip("openpyxl")
    wb = openpyxl.Workbook()
    wb.active.append(["d", "ip"])
    wb.active.append(["=cmd|' /C calc'!A0", "=1+1"])
    wb.active["A2"].data_type = "s"  # texto que parece fórmula, guardado como cadena
    wb.create_sheet("Otra").append(["z"])
    buf = io.BytesIO()
    wb.save(buf)
    data = buf.getvalue()
    pg = parse("core.table", data, "a.xlsx", MAP)
    assert pg.entities and pg.entities[0].value == "=cmd|' /C calc'!A0"  # texto, nunca evaluado
    assert preview("core.table", data, "a.xlsx").sheets
    with pytest.raises(FormatError):
        parse("core.table", data, "a.xlsx", MAP, sheet="No existe")
    files = unzip(data)
    files["xl/workbook.xml"] = re.sub(rb"<sheet\b[^>]*/>", b"", files["xl/workbook.xml"])
    with pytest.raises(FormatError):
        preview("core.table", zip_of(files), "a.xlsx")


# --------------------------------------------------------------------------------- ida y vuelta CSV


VALUES = ["=1+1", "+1", "-1", "-5", "@SUM(A1)", "\t=1", "\r=1", "'x", "''x", "'=1", "=", "+", "-", "@", "＝1", "−5", "ñ=1", "a,b", 'a"b', "a\nb", "x\r\ny", " =1", "0=1", " =1", "ok", "a b", "😀"]  # fmt: skip


def csv_graph(vals: list[str]) -> tuple:
    ents = [{"id": f"e{i}", "type_id": "rastro.Phrase", "value": v, "value_norm": v, "properties": {"p": v},
             "x": None, "y": None, "note": v, "weight": 0, "bookmark": None} for i, v in enumerate(vals)]  # fmt: skip
    return ents, [{"id": "l1", "source_id": "e0", "target_id": "e1", "label": vals[0], "direction": "forward", "count": 1, "properties": {}}]  # fmt: skip


def test_csv_exportado_neutraliza_y_la_vuelta_es_exacta() -> None:
    ents, links = csv_graph(VALUES)
    out = spec("exp:core.csv").write(base_graph(entities=ents, links=links))
    raw = unzip(out)
    assert raw["entities.csv"].startswith(b"\xef\xbb\xbf") and raw["links.csv"].startswith(
        b"\xef\xbb\xbf"
    )
    for name in ("entities.csv", "links.csv"):
        for row in csv.DictReader(io.StringIO(raw[name].decode("utf-8-sig"), newline="")):
            for k, v in row.items():
                if k in {"value", "note", "label", "p:p", "bookmark"}:
                    assert not v or v[0] not in "=+-@\t\r", f"{k}={v!r} sin neutralizar"
    pg = parse("core.csv_pair", out, "a.zip")
    assert [e.value for e in pg.entities] == VALUES
    assert [e.note for e in pg.entities] == VALUES
    assert [e.properties.get("p") for e in pg.entities] == VALUES
    assert pg.links[0].label == VALUES[0]


@pytest.mark.parametrize("v", VALUES)
def test_csv_ida_y_vuelta_valor_a_valor(v: str) -> None:
    ents, links = csv_graph([v, "otro"])
    pg = parse(
        "core.csv_pair", spec("exp:core.csv").write(base_graph(entities=ents, links=links)), "a.zip"
    )
    assert pg.entities[0].value == v and pg.entities[0].note == v


def test_csv_pair_hostil() -> None:
    good = unzip(spec("exp:core.csv").write(base_graph()))
    cases = [
        {"entities.csv": b"id,type,value\n" + b"e%d,rastro.Phrase,x\n" * 0},
        {**good, "links.csv": b"source,target\nzz,yy\n"},
        {**good, "entities.csv": good["entities.csv"] + good["entities.csv"].split(b"\r\n", 1)[1]},
        {"links.csv": good["links.csv"]},
        {**good, "../evil.csv": b"x"},
        {**good, "entities.csv": b"\xff\xfe\x00\x00" * 10},
        {**good, "entities.csv": ",".join(f"c{i}" for i in range(1001)).encode() + b"\n"},
        {**good, "entities.csv": b"id,type,value,x\ne1,rastro.Phrase,v,nan\ne2,rastro.Phrase,v,inf\n"},
        {**good, "entities.csv": b"id,type,value,weight\ne1,rastro.Phrase,v,abc\n"},
    ]  # fmt: skip
    for c in cases:
        pg = only_format_error(parse, "core.csv_pair", zip_of(c), "a.zip")
        if pg is not None:
            assert_consistent(pg)


# ------------------------------------------------------------------------------------------------- fuzz


def mutate(rnd: random.Random, good: bytes) -> bytes:
    b = bytearray(good)
    for _ in range(rnd.randint(1, 6)):
        op = rnd.randrange(4)
        i = rnd.randrange(len(b))
        if op == 0:
            b[i] = rnd.randrange(256)
        elif op == 1:
            del b[i : i + rnd.randint(1, 8)]
        elif op == 2:
            b[i:i] = rnd.choice(
                [b"<!DOCTYPE", b"&", b'"', b"\x00", b"]]>", b"{", b"-1", b"NaN", b",", b"\xff\xfe"]
            )
        else:
            b = b[: max(1, i)]
        if not b:
            b = bytearray(b"x")
    return bytes(b)


def mutate_inside(rnd: random.Random, zipped: bytes) -> bytes:
    files = unzip(zipped)
    n = rnd.choice(
        [k for k in files if k != "manifest.json" and not k.endswith("/")] or list(files)
    )
    files[n] = mutate(rnd, files[n]) if files[n] else b"x"
    return zip_of(rehash(files) if "manifest.json" in files else files)


FUZZ = {
    "core.rastro": (rastro_bytes(), "a.rastro", None),
    "core.graphml": (GRAPHML, "a.graphml", None),
    "core.csv_pair": (spec("exp:core.csv").write(base_graph()), "a.zip", None),
    "core.table": (CSV, "a.csv", MAP),
    "core.mtgx": (mtgx(), "a.mtgx", {"types": {"maltego.Domain": "rastro.Domain"}}),
}


@pytest.mark.parametrize("fid", sorted(FUZZ))
def test_fuzz_solo_formaterror(fid: str) -> None:
    good, fname, mapping = FUZZ[fid]
    rnd = random.Random(20261219)
    for i in range(300):
        data = (
            mutate(rnd, good)
            if i % 2 == 0 or not good.startswith(b"PK")
            else mutate_inside(rnd, good)
        )
        try:
            pg = parse(fid, data, fname, mapping)
        except FormatError:
            continue
        assert_consistent(pg)


def test_fuzz_xlsx_y_preview() -> None:
    pytest.importorskip("openpyxl")
    good = xlsx([["a", "b"], ["x", "y"]])
    rnd = random.Random(7)
    for i in range(120):
        data = mutate(rnd, good) if i % 2 else mutate_inside(rnd, good)
        for fn in (
            lambda d=data: parse("core.table", d, "a.xlsx", MAP),
            lambda d=data: preview("core.table", d, "a.xlsx"),
        ):
            only_format_error(fn)


def test_fuzz_mapeos_aleatorios() -> None:
    rnd = random.Random(3)
    atoms = [0, 1, 2, -1, True, False, None, "0", 1.5, 10**20, [], {}, "x", "rastro.Domain"]
    for _ in range(400):
        m = {
            "header": rnd.choice([True, False, None, "x"]),
            "columns": [{"index": rnd.choice(atoms), "role": rnd.choice(["entity", "property", "ignore", None, 3]), "type_id": rnd.choice(atoms), "of": rnd.choice(atoms), "name": rnd.choice(atoms)} for _ in range(rnd.randint(0, 4))],
            "links": [{"source": rnd.choice(atoms), "target": rnd.choice(atoms), "label": rnd.choice(atoms)} for _ in range(rnd.randint(0, 3))],
        }  # fmt: skip
        pg = only_format_error(parse, "core.table", CSV, "a.csv", m)
        if pg is not None:
            assert_consistent(pg)
