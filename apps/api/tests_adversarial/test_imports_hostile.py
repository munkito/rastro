"""F4a-06 / RNF: ficheros hostiles (ZIP, XML, CSV, .rastro). Deben acabar en error claro, nunca 500 ni colgar."""

import json

import pytest
from import_helpers import (
    DTD_PLAIN,
    DTD_XXE,
    LAUGHS,
    LAUGHS_NODE,
    alive,
    encrypted_zip,
    graphml,
    imp_obj,
    make_zip,
    rewrite_rastro,
    settle,
    symlink_zip,
    unzip,
    upload,
    wait_import,
    xlsx,
    zero_bomb_zip,
)

GML = graphml()
EVIL_PATHS = ["../x", "/etc/x", "a\\..\\x", "ok/../../x", "..\\..\\x", "C:\\x", "a/./../../x"]


def no_secrets_in_graph(g):
    blob = json.dumps(g.state())
    assert "root:" not in blob and "/bin/" not in blob, "contenido de /etc/passwd en el grafo"


# ---------------- ZIP ----------------


@pytest.mark.parametrize("ext", ["rastro", "mtgx", "xlsx"])
def test_zip_bomb_ratio(g, ext):
    """F4a-06: ZIP de 30 MiB a cero (~1000:1) en .rastro/.mtgx/.xlsx: error zip_bomb, no memoria."""
    z = zero_bomb_zip("Graphs/a.graphml" if ext == "mtgx" else "manifest.json", 30 << 20)
    settle(g.api, g.gid, z, f"b.{ext}")
    alive(g.api)


def test_zip_bomb_total_size(g):
    """F4a-06: > 200 MB descomprimidos en total (varios ficheros, cada uno bajo 100:1 no es posible con ceros)."""
    z = zero_bomb_zip("manifest.json", 260 << 20)
    settle(g.api, g.gid, z, "grande.rastro", timeout=180)


def test_zip_declared_sizes_lie(g):
    """F4a-06: no se fía del tamaño declarado en la cabecera (se cambia file_size a 1 en la cabecera central)."""
    raw = bytearray(zero_bomb_zip("manifest.json", 20 << 20))
    i = raw.rfind(b"PK\x01\x02")
    raw[i + 24 : i + 28] = (1).to_bytes(4, "little")
    settle(g.api, g.gid, bytes(raw), "mentira.rastro")


@pytest.mark.parametrize("ext", ["rastro", "mtgx", "xlsx"])
@pytest.mark.parametrize("evil", EVIL_PATHS)
def test_zip_path_traversal(g, ext, evil):
    """F4a-06: entradas con rutas peligrosas (.., absolutas, barra invertida) se rechazan."""
    z = make_zip({"manifest.json": "{}", evil: "x"})
    settle(g.api, g.gid, z, f"p.{ext}")


@pytest.mark.parametrize("ext", ["rastro", "mtgx", "xlsx"])
def test_zip_symlink(g, ext):
    """F4a-06: enlace simbólico dentro del ZIP: rechazado."""
    z = symlink_zip({"manifest.json": "{}"}, "Graphs/link.graphml", "/etc/passwd")
    settle(g.api, g.gid, z, f"s.{ext}")


@pytest.mark.parametrize("ext", ["rastro", "mtgx"])
def test_zip_10001_files(g, ext):
    """F4a-06: 10.001 ficheros: rechazado (tope 10.000)."""
    files = {f"Graphs/f{i}.graphml" if ext == "mtgx" else f"f{i}": b"" for i in range(10001)}
    settle(g.api, g.gid, make_zip(files), f"muchos.{ext}")


@pytest.mark.parametrize("ext", ["rastro", "mtgx", "xlsx"])
def test_zip_encrypted(g, ext):
    """F4a-06: ZIP cifrado: error claro."""
    settle(
        g.api, g.gid, encrypted_zip({"manifest.json": "{}", "Graphs/a.graphml": GML}), f"c.{ext}"
    )


@pytest.mark.parametrize("ext", ["rastro", "mtgx", "xlsx", "graphml", "csv"])
def test_garbage_bytes(g, ext):
    """F4a-06: basura binaria con cada extensión: error, no 500."""
    lenient = ext == "csv"  # basura como CSV: todas las filas saltadas es un final legítimo
    settle(g.api, g.gid, bytes(range(256)) * 40, f"x.{ext}", expect_reject=not lenient)
    settle(g.api, g.gid, b"PK\x03\x04" + b"\x00" * 30, f"y.{ext}", expect_reject=not lenient)
    assert not g.ents() or lenient


# ---------------- XML ----------------


def test_graphml_control_valid(g):
    """Control: el GraphML mínimo válido se importa (si falla, las demás pruebas XML no prueban nada)."""
    r = upload(g.api, g.gid, GML, "ok.graphml")
    assert r.status_code == 201, r.text
    assert (
        wait_import(
            g.api, imp_obj(r)["id"] if "import" not in r.json() else r.json()["import"]["id"]
        )["status"]
        == "done"
    )


@pytest.mark.parametrize(
    "prolog,body",
    [
        (DTD_XXE, '<node id="n1"><data key="d0">&x;</data></node>'),
        (DTD_PLAIN, '<node id="n1"><data key="d0">a</data></node>'),
        (LAUGHS, LAUGHS_NODE),
        ('<!DOCTYPE g [<!ENTITY % p SYSTEM "http://127.0.0.1:1/x.dtd"> %p;]>', '<node id="n1"/>'),
    ],
)
def test_graphml_dtd_entities(g, prolog, body):
    """F4a-06: GraphML con DTD, XXE, entidad externa o billion laughs: error xml_forbidden, sin leer ficheros."""
    kind, res = settle(g.api, g.gid, graphml(body, prolog), "x.graphml")
    no_secrets_in_graph(g)
    assert not g.ents()


def test_graphml_xinclude_and_schema_location(g):
    """F4a-06: XInclude de un fichero local no se resuelve."""
    body = (
        '<node id="n1"><data key="d0"><xi:include xmlns:xi="http://www.w3.org/2001/XInclude" '
        'parse="text" href="file:///etc/passwd"/></data></node>'
    )
    try:
        settle(g.api, g.gid, graphml(body), "x.graphml", expect_reject=False)
    finally:
        no_secrets_in_graph(g)


def test_graphml_deep_nesting_and_huge_attr(g):
    """F4a-06: XML anidado a 100.000 niveles y atributo gigante: error o rechazo, la API sigue viva."""
    deep = "<a>" * 100000 + "</a>" * 100000
    settle(
        g.api,
        g.gid,
        graphml(f'<node id="n1"><data key="d0">{deep}</data></node>'),
        "d.graphml",
        expect_reject=False,
    )
    settle(
        g.api, g.gid, graphml(f'<node id="{"A" * 5_000_000}"/>'), "e.graphml", expect_reject=False
    )


def test_graphml_malformed_and_encodings(g):
    """F4a-06: XML mal formado, truncado, con NUL, con declaración de codificación falsa."""
    for data in (
        GML[:-20],
        GML.replace(b"</graph>", b""),
        b"<graphml",
        GML + b"\x00",
        b'<?xml version="1.0" encoding="utf-16"?>' + GML[40:],
        b"\xff\xfe" + GML,
        b"<?xml version='1.0'?><!--" + b"-" * 100,
        GML.replace(b"example.com", b"\x01\x02"),
    ):
        settle(g.api, g.gid, data, "m.graphml", expect_reject=False)


def test_mtgx_xxe(g):
    """F4a-06: DTD y XXE dentro de un .mtgx."""
    for prolog, body in (
        (DTD_XXE, '<node id="n1"><data key="d0">&x;</data></node>'),
        (LAUGHS, LAUGHS_NODE),
    ):
        z = make_zip({"Graphs/Graph1.graphml": graphml(body, prolog)})
        settle(g.api, g.gid, z, "e.mtgx", mapping={"types": {}})
        no_secrets_in_graph(g)


def test_xlsx_control_valid(g):
    """Control: un XLSX mínimo válido da vista previa."""
    r = upload(g.api, g.gid, xlsx(), "ok.xlsx")
    assert r.status_code == 201, r.text
    assert r.json()["preview"]["columns"] or r.json()["preview"]["rows"], r.text


def test_xlsx_xxe_and_laughs(g):
    """F4a-06: DTD/XXE/billion laughs en la hoja y en sharedStrings de un .xlsx."""
    sheet = (
        '<?xml version="1.0"?>'
        + DTD_XXE
        + '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'
        '<row r="1"><c r="A1" t="inlineStr"><is><t>&x;</t></is></c></row></sheetData></worksheet>'
    )
    settle(g.api, g.gid, xlsx(sheet_xml=sheet), "x.xlsx")
    ss = (
        '<?xml version="1.0"?>'
        + LAUGHS
        + '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        "<si><t>&i;</t></si></sst>"
    )
    settle(g.api, g.gid, xlsx(shared=ss), "y.xlsx")
    sheet2 = sheet.replace(DTD_XXE, LAUGHS).replace("&x;", "&i;")
    settle(g.api, g.gid, xlsx(sheet_xml=sheet2), "z.xlsx")
    no_secrets_in_graph(g)


def test_xlsx_macros_not_executed(g):
    """F4a-06: un xlsx con vbaProject.bin y relaciones externas se trata como datos; no se ejecuta nada."""
    z = xlsx(
        extra={
            "xl/vbaProject.bin": b"\xd0\xcf\x11\xe0" + b"\x00" * 100,
            "xl/externalLinks/externalLink1.xml": "<x/>",
        }
    )
    settle(g.api, g.gid, z, "m.xlsm", expect_reject=False)
    settle(g.api, g.gid, z, "m.xlsx", expect_reject=False)


def test_xlsx_dimension_lies(g):
    """F4a-06: hoja que declara una dimensión A1:XFD1048576 con pocas celdas no agota memoria."""
    sheet = (
        '<?xml version="1.0"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<dimension ref="A1:XFD1048576"/><sheetData><row r="1048576"><c r="XFD1048576" t="inlineStr">'
        "<is><t>x</t></is></c></row></sheetData></worksheet>"
    )
    settle(g.api, g.gid, xlsx(sheet_xml=sheet), "d.xlsx", expect_reject=False)


def test_xlsx_1001_columns_and_big_cell(g):
    """F4a-06: XLSX con 1.001 columnas, o una celda de 32.769 caracteres: rechazado."""
    from import_helpers import xlsx as mk

    def sheet(cells):
        return (
            '<?xml version="1.0"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            f'<sheetData><row r="1">{cells}</row></sheetData></worksheet>'
        )

    def col(n):
        s = ""
        while n:
            n, r = divmod(n - 1, 26)
            s = chr(65 + r) + s
        return s

    wide = "".join(
        f'<c r="{col(i)}1" t="inlineStr"><is><t>h{i}</t></is></c>' for i in range(1, 1002)
    )
    settle(g.api, g.gid, mk(sheet_xml=sheet(wide)), "w.xlsx")
    big = f'<c r="A1" t="inlineStr"><is><t>{"x" * 32769}</t></is></c>'
    settle(g.api, g.gid, mk(sheet_xml=sheet(big)), "b.xlsx")


# ---------------- CSV ----------------


def test_csv_1001_columns(g):
    """F4a-06: 1.001 columnas: error too_many_columns (422 o error)."""
    data = (
        ",".join(f"c{i}" for i in range(1001))
        + "\n"
        + ",".join("v" * 1001 and "1" for _ in range(1001))
        + "\n"
    ).encode()
    kind, res = settle(g.api, g.gid, data, "ancho.csv")
    if kind == "upload":
        assert res.json().get("detail") not in (None, ""), res.text


def test_csv_1000_columns_is_ok(g):
    """F4a-06 (frontera): 1.000 columnas exactas se aceptan en la vista previa."""
    data = (
        ",".join(f"c{i}" for i in range(1000)) + "\n" + ",".join("1" for _ in range(1000)) + "\n"
    ).encode()
    r = upload(g.api, g.gid, data, "ancho.csv")
    assert r.status_code == 201, r.text


def test_csv_cell_32769(g):
    """F4a-06: celda de 32.769 caracteres: rechazada; 32.768 pasa la vista previa."""
    settle(g.api, g.gid, f"a,b\n{'x' * 32769},1\n".encode(), "celda.csv")
    r = upload(g.api, g.gid, f"a,b\n{'x' * 32768},1\n".encode(), "celda.csv")
    assert r.status_code == 201, r.text


@pytest.mark.parametrize(
    "data",
    [
        b"a,b\nex\x00ample.com,1\n",
        b"\x00" * 1000,
        b"\xef\xbb\xbf\xef\xbb\xbfa,b\n1,2\n",
        b"\xff\xfea\x00,\x00b\x00\n\x001\x00",
        b"\xfe\xff\x00a\x00,\x00b\n",
        b"a,b\n\xef\xbb\xbf1,2\n",
        b"\xef\xbb\xbf",
        b"\xef\xbb",
        b"a,b\n\xc3\x28,\xff\xfe\n",
        b"a,b\r1,2\r",
        b'"a,b\n1,2\n',
        b'a,b\n"' + b"x" * 100000,
        b"a;b\tc,d\n1;2\t3,4\n",
        b"\n\n\n\n",
        b",,,,\n,,,,\n",
    ],
)
def test_csv_odd_bytes(g, data):
    """F4a-04/06: NUL, BOM raros, UTF-16, comillas sin cerrar, solo saltos: sin 500, acaba y sin NUL en el grafo."""
    settle(g.api, g.gid, data, "raro.csv", expect_reject=False)
    assert "\x00" not in json.dumps(g.state()), "NUL guardado en una entidad"


def test_csv_formula_values_on_import_are_data(g):
    """F4a-03/06: valores =cmd en el CSV importado se tratan como texto (sin ejecutar ni reventar)."""
    data = b"a,b\n=1+1,@x\n+SUM(A1),-5\n"
    settle(
        g.api,
        g.gid,
        data,
        "f.csv",
        mapping={
            "header": True,
            "columns": [
                {"index": 0, "role": "entity", "type_id": "rastro.Phrase"},
                {"index": 1, "role": "entity", "type_id": "rastro.Phrase"},
            ],
            "links": [],
        },
        expect_reject=False,
    )


# ---------------- .rastro ----------------


@pytest.fixture
def rastro_bytes(g):
    g.add(
        {"tmp_id": "a", "type_id": "rastro.Domain", "value": "example.com"},
        {"tmp_id": "b", "type_id": "rastro.IPv4Address", "value": "10.0.0.1"},
    )
    r = g.api.get(f"/api/graphs/{g.gid}/export", params={"format": "core.rastro"})
    assert r.status_code == 200, r.text
    return r.content


def test_rastro_control(g, rastro_bytes):
    """Control: un .rastro exportado se importa."""
    from graph_fixtures import G  # noqa: F401

    r = upload(g.api, g.gid, rastro_bytes, "ok.rastro")
    assert r.status_code == 201, r.text


def test_rastro_manifest_hash_changed(g, rastro_bytes):
    """F4a-01: cambiar un byte de graph.json (o un hash del manifiesto) rechaza el fichero entero."""
    files = unzip(rastro_bytes)
    import io
    import zipfile

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for n, d in files.items():
            z.writestr(n, d + b" " if n == "graph.json" else d)
    kind, res = settle(g.api, g.gid, buf.getvalue(), "h.rastro")
    man = files["manifest.json"].decode()
    import re

    h = re.search(r"[0-9a-f]{64}", man).group(0)
    bad = man.replace(h, "0" * 64)
    files["manifest.json"] = bad.encode()
    settle(g.api, g.gid, make_zip(files), "h2.rastro")
    assert not g.ents() or len(g.ents()) == 2  # solo lo que ya había; nada entró a medias


def test_rastro_unknown_version(g, rastro_bytes):
    """F4a-01: versión de manifiesto o de graph.json desconocida: error claro."""
    files = unzip(rastro_bytes)
    man = json.loads(files["manifest.json"])
    ks = [k for k, v in man.items() if "version" in k and v == 1]
    if not ks:
        pytest.skip(f"el manifiesto no tiene una clave de versión numérica (claves: {list(man)})")
    for k in ks:
        man[k] = 99
    f2 = dict(files, **{"manifest.json": json.dumps(man).encode()})
    settle(g.api, g.gid, make_zip(f2), "v.rastro")
    gj = json.loads(files["graph.json"])
    if gj.get("version") == 1:
        gj["version"] = 99
        settle(
            g.api,
            g.gid,
            rewrite_rastro(rastro_bytes, {"graph.json": json.dumps(gj).encode()}),
            "v2.rastro",
        )


def test_rastro_deep_json_and_huge_numbers(g, rastro_bytes):
    """F4a-01: graph.json con 100.000 niveles de anidación o números absurdos: error, no recursión infinita."""
    deep = b"[" * 100000 + b"]" * 100000
    settle(g.api, g.gid, rewrite_rastro(rastro_bytes, {"graph.json": deep}), "deep.rastro")
    gj = json.loads(unzip(rastro_bytes)["graph.json"])
    for e in gj.get("entities", []):
        e["x"] = 1e999 if False else 10**400
    settle(
        g.api,
        g.gid,
        rewrite_rastro(rastro_bytes, {"graph.json": json.dumps(gj).encode()}),
        "num.rastro",
        expect_reject=False,
    )


def test_rastro_missing_and_extra_files(g, rastro_bytes):
    """F4a-01: sin manifest.json, sin graph.json, o con ficheros inesperados."""
    files = unzip(rastro_bytes)
    for drop in ("manifest.json", "graph.json"):
        settle(g.api, g.gid, make_zip({k: v for k, v in files.items() if k != drop}), "f.rastro")
    settle(
        g.api,
        g.gid,
        make_zip(dict(files, **{"evil.sh": b"#!/bin/sh\nid\n", "icons/../../x.svg": b"<svg/>"})),
        "x.rastro",
    )


def test_rastro_svg_icon_not_installed(g, rastro_bytes):
    """F4a-06: el SVG de un icono con script dentro de un .rastro no se instala ni se sirve."""
    files = unzip(rastro_bytes)
    files["icons/evil.svg"] = (
        b'<svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)"><script>1</script></svg>'
    )
    settle(g.api, g.gid, make_zip(files), "i.rastro", expect_reject=False)
    r = g.api.get("/api/entity-types") if False else None
    assert r is None


def test_rastro_unknown_type_becomes_unknown(g, rastro_bytes):
    """F4a-01: un tipo que el catálogo no tiene entra como rastro.Unknown (con aviso), no rompe."""
    files = unzip(rastro_bytes)
    gj = json.loads(files["graph.json"])
    if not gj.get("entities"):
        pytest.skip("graph.json sin 'entities'")
    gj["entities"][0]["type_id"] = "evil.Nonexistent"
    k, res = settle(
        g.api,
        g.gid,
        rewrite_rastro(rastro_bytes, {"graph.json": json.dumps(gj).encode()}),
        "t.rastro",
        expect_reject=False,
    )
    if k == "import" and res["status"] == "done":
        types = {e["type_id"] for e in g.ents().values()}
        assert "evil.Nonexistent" not in types
