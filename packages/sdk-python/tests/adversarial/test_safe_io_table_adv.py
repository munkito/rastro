"""Pruebas adversariales de `read_csv`, `read_xlsx` y `neutralize` (F4a-03, F4a-04, F4a-06; PLAN §1.5).

Requisito atacado: 1.000 columnas, 200.000 filas y 32.768 caracteres por celda como máximo, XLSX sin evaluar
fórmulas ni aceptar DTD, y neutralización de celdas que una hoja ejecutaría como fórmula.
"""

import io
import random
import re
import zipfile

import pytest
from adv_safe_helpers import CODE_RE, MB, bounded, make_zip

from rastro_sdk.safe_io import FormatError, Limits, neutralize, read_csv, read_xlsx

# -------------------------------------------------------------------------------------------------- CSV


def csv_cols(n: int) -> bytes:
    return (",".join(f"c{i}" for i in range(n)) + "\n").encode()


def test_csv_1000_columnas_pasan_1001_no() -> None:
    assert len(read_csv(csv_cols(1000)).rows[0]) == 1000
    with pytest.raises(FormatError) as ei:
        read_csv(csv_cols(1001))
    assert ei.value.code == "too_many_columns"


def test_csv_columnas_en_fila_posterior() -> None:
    data = b"a,b\n" + ",".join("x" * 3 for _ in range(1001)).encode() + b"\n"
    with pytest.raises(FormatError) as ei:
        read_csv(data)
    assert ei.value.code == "too_many_columns"


def test_csv_celda_32768_pasa_32769_no() -> None:
    assert len(read_csv(b"a,b\n" + b"x" * 32768 + b",1\n").rows[1][0]) == 32768
    with pytest.raises(FormatError) as ei:
        read_csv(b"a,b\n" + b"x" * 32769 + b",1\n")
    assert CODE_RE.match(ei.value.code)


def test_csv_celda_gigante_con_comillas() -> None:
    data = b'a\n"' + b"x" * (50 * MB) + b'"\n'
    with bounded(), pytest.raises(FormatError):
        read_csv(data)


def test_csv_200000_filas_pasan_200001_no() -> None:
    ok = b"v\n" * 200_000
    assert len(read_csv(ok).rows) == 200_000
    with pytest.raises(FormatError) as ei:
        read_csv(b"v\n" * 200_001)
    assert ei.value.code == "too_many_rows"


def test_csv_max_rows_corta_y_marca_truncado() -> None:
    t = read_csv(b"v\n" * 300_000, max_rows=20)
    assert t.truncated is True and len(t.rows) == 20
    t = read_csv(b"v\n" * 5, max_rows=20)
    assert t.truncated is False and len(t.rows) == 5


def test_csv_max_rows_exacto_no_marca_truncado_o_si_hay_mas() -> None:
    assert read_csv(b"v\n" * 21, max_rows=20).truncated is True


def test_csv_nul_no_revienta() -> None:
    try:
        t = read_csv(b"a,b\n1,x\x00y\n")
    except FormatError:
        return
    assert isinstance(t.rows, list)  # los NUL los valida después el esquema de la entidad


def test_csv_comillas_sin_cerrar() -> None:
    try:
        read_csv(b'a,b\n1,"sin cerrar\n2,3\n' * 3)
    except FormatError:
        pass


def test_csv_comilla_sin_cerrar_enorme_no_agota_memoria() -> None:
    data = b'a,b\n"' + b"x,\n" * (20 * MB // 3)
    with bounded(), pytest.raises(FormatError):
        read_csv(data)


def test_csv_separadores_mezclados() -> None:
    try:
        t = read_csv(b"a,b;c\td\n1;2,3\t4\n")
    except FormatError:
        return
    assert t.delimiter in {",", ";", "\t"}


@pytest.mark.parametrize("delim", [",", ";", "\t"])
def test_csv_detecta_separador(delim: str) -> None:
    t = read_csv(f"a{delim}b{delim}c\n1{delim}2{delim}3\n".encode())
    assert t.rows == [["a", "b", "c"], ["1", "2", "3"]] and t.delimiter == delim


def test_csv_latin1_y_utf8_bom() -> None:
    t = read_csv("n;ñ\ná;é\n".encode("latin-1"))
    assert t.rows == [["n", "ñ"], ["á", "é"]]
    t = read_csv(b"\xef\xbb\xbf" + "n;ñ\n1;ü\n".encode())
    assert t.rows[0] == ["n", "ñ"] and t.rows[1] == ["1", "ü"]
    assert t.encoding.lower().replace("_", "-") in {"utf-8", "utf-8-sig", "utf8"}


def test_csv_utf16_y_bytes_invalidos_no_revientan() -> None:
    for data in ["a,b\n1,2\n".encode("utf-16"), b"\xff\xfe\xfd" * 100, bytes(range(256)) * 10]:
        try:
            read_csv(data)
        except FormatError:
            pass


def test_csv_filas_vacias_y_vacio() -> None:
    t = read_csv(b"a,b\n\n\n\nc,d\n\n")
    assert ["c", "d"] in t.rows and ["a", "b"] in t.rows
    try:
        read_csv(b"")
    except FormatError:
        pass


def test_csv_fuzz_solo_formaterror() -> None:
    rnd = random.Random(5)
    good = 'a;b;c\n1;"x;y";3\nñ;é;"q""r"\n'.encode()
    for _ in range(600):
        b = bytearray(good)
        for _ in range(rnd.randint(1, 6)):
            b[rnd.randrange(len(b))] = rnd.randrange(256)
        try:
            read_csv(bytes(b))
        except FormatError:
            pass


# ------------------------------------------------------------------------------------------------ XLSX

openpyxl = pytest.importorskip("openpyxl")


def make_xlsx(
    rows: list[list], sheets: dict[str, list[list]] | None = None, hidden: tuple[str, ...] = ()
) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Hoja1"
    for r in rows:
        ws.append(r)
    for name, rs in (sheets or {}).items():
        w = wb.create_sheet(name)
        for r in rs:
            w.append(r)
    for h in hidden:
        wb[h].sheet_state = "hidden"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def rewrite(data: bytes, fn) -> bytes:
    """Reescribe los miembros de un ZIP: fn(nombre, cuerpo) -> cuerpo nuevo o None para quitarlo."""
    out = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(data)) as zin,
        zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout,
    ):
        for n in zin.namelist():
            body = fn(n, zin.read(n))
            if body is not None:
                zout.writestr(n, body)
    return out.getvalue()


def test_xlsx_basico_y_hojas() -> None:
    t = read_xlsx(make_xlsx([["a", "b"], [1, "x"]], {"Otra": [["z"]]}))
    assert t.rows[0] == ["a", "b"] and t.rows[1][1] == "x"
    assert set(t.sheets) >= {"Hoja1", "Otra"}
    assert read_xlsx(make_xlsx([["a"]], {"Otra": [["z"]]}), sheet="Otra").rows == [["z"]]


def test_xlsx_hoja_inexistente() -> None:
    with pytest.raises(FormatError):
        read_xlsx(make_xlsx([["a"]]), sheet="No existe")


def test_xlsx_formulas_no_se_evaluan() -> None:
    cells = [
        "=1+1",
        '=HYPERLINK("http://127.0.0.1:1/x","y")',
        "=cmd|' /C calc'!A0",
        "=SUM(A1:A1)",
        "@SUM(1)",
    ]
    t = read_xlsx(make_xlsx([cells]))
    row = t.rows[0]
    assert row[0] != "2" and row[1] != "y" and row[3] != "0"
    assert all(isinstance(c, str) for c in row)


def test_xlsx_formula_con_valor_en_cache_se_lee_como_texto_o_valor() -> None:
    def put_cache(n: str, b: bytes) -> bytes:
        if n == "xl/worksheets/sheet1.xml":
            return re.sub(rb"<v\s*/>|<v></v>", b"<v>7</v>", b)
        return b

    t = read_xlsx(rewrite(make_xlsx([["=1+1"]]), put_cache))
    assert t.rows[0][0] in {"7", "=1+1", ""}


def test_xlsx_hojas_ocultas_no_revientan() -> None:
    data = make_xlsx([["v"]], {"Oculta": [["secreto"]]}, hidden=("Oculta",))
    t = read_xlsx(data)
    assert t.rows[0] == ["v"]
    try:
        assert read_xlsx(data, sheet="Oculta").rows == [["secreto"]]
    except FormatError:
        pass


def test_xlsx_sin_hojas() -> None:
    def drop(n: str, b: bytes) -> bytes | None:
        if n == "xl/workbook.xml":
            return re.sub(rb"<sheet\b[^>]*/>", b"", b)
        return b

    with pytest.raises(FormatError):
        read_xlsx(rewrite(make_xlsx([["a"]]), drop))


@pytest.mark.parametrize(
    "member",
    [
        "xl/worksheets/sheet1.xml",
        "xl/sharedStrings.xml",
        "xl/workbook.xml",
        "xl/styles.xml",
        "[Content_Types].xml",
        "docProps/core.xml",
        "_rels/.rels",
    ],
)
@pytest.mark.parametrize("payload", ["dtd", "xxe", "laughs"])
def test_xlsx_dtd_en_cualquier_xml(member: str, payload: str) -> None:
    dtd = {
        "dtd": "<!DOCTYPE x [<!ENTITY e 'v'>]>",
        "xxe": '<!DOCTYPE x [<!ENTITY e SYSTEM "file:///etc/passwd">]>',
        "laughs": "<!DOCTYPE x [<!ENTITY a 'lol'><!ENTITY b '"
        + "&a;" * 10
        + "'><!ENTITY c '"
        + "&b;" * 10
        + "'><!ENTITY d '"
        + "&c;" * 10
        + "'><!ENTITY f '"
        + "&d;" * 10
        + "'>]>",
    }[payload].encode()
    seen = []

    def inject(n: str, b: bytes) -> bytes:
        if n != member:
            return b
        seen.append(n)
        i = b.index(b"?>") + 2 if b.startswith(b"<?xml") else 0
        return b[:i] + dtd + b[i:]

    data = rewrite(make_xlsx([["a", "b"], ["x", "y"]]), inject)
    if not seen:
        pytest.skip(f"el XLSX de prueba no trae {member}")
    with bounded(max_mb=200, max_s=15):
        try:
            read_xlsx(data)
        except FormatError as e:
            assert e.code in {"xml_forbidden", "xlsx_invalid", "zip_invalid"}, e.code
            if member in {"xl/worksheets/sheet1.xml", "xl/sharedStrings.xml"}:
                assert e.code == "xml_forbidden"
        else:
            if member in {"xl/worksheets/sheet1.xml", "xl/sharedStrings.xml"}:
                pytest.fail("aceptó un DTD en un XML de datos")


def test_xlsx_1000_columnas_pasan_1001_no() -> None:
    assert len(read_xlsx(make_xlsx([list(range(1000))])).rows[0]) == 1000
    with pytest.raises(FormatError) as ei:
        read_xlsx(make_xlsx([list(range(1001))]))
    assert ei.value.code == "too_many_columns"


def test_xlsx_filas_y_celda_con_limites_pequenos() -> None:
    lim = Limits(max_rows=100, max_cell=10)
    assert len(read_xlsx(make_xlsx([["a"]] * 100), lim).rows) == 100
    with pytest.raises(FormatError) as ei:
        read_xlsx(make_xlsx([["a"]] * 101), lim)
    assert ei.value.code == "too_many_rows"
    with pytest.raises(FormatError):
        read_xlsx(make_xlsx([["x" * 11]]), lim)
    t = read_xlsx(make_xlsx([["a"]] * 500), lim, max_rows=5)
    assert t.truncated and len(t.rows) == 5


def test_xlsx_dimension_falsa_gigante() -> None:
    def fake_dim(n: str, b: bytes) -> bytes:
        if n == "xl/worksheets/sheet1.xml":
            return re.sub(rb'<dimension ref="[^"]*"', b'<dimension ref="A1:XFD1048576"', b)
        return b

    data = rewrite(make_xlsx([["a", "b"]]), fake_dim)
    with bounded(max_mb=300, max_s=20):
        try:
            t = read_xlsx(data)
        except FormatError as e:  # rechazarlo con código claro es aceptable
            assert e.code in {"too_many_columns", "too_many_rows", "xlsx_invalid"}
            return
    assert len(t.rows) < 10


def test_xlsx_basura_y_truncado() -> None:
    good = make_xlsx([["a", "b"], [1, 2]])
    for data in [
        b"",
        b"not xlsx",
        good[:100],
        good[: len(good) // 2],
        make_zip({"a.txt": b"x"}),
        make_zip({}),
    ]:
        with pytest.raises(FormatError):
            read_xlsx(data)


def test_xlsx_fuzz_solo_formaterror() -> None:
    rnd = random.Random(42)
    good = make_xlsx([["a", "b"], ["x", "y"]])
    members = {}
    with zipfile.ZipFile(io.BytesIO(good)) as z:
        members = {n: z.read(n) for n in z.namelist()}
    names = [n for n in members if n.endswith(".xml")]
    for _ in range(150):
        m = dict(members)
        n = rnd.choice(names)
        b = bytearray(m[n])
        for _ in range(rnd.randint(1, 4)):
            b[rnd.randrange(len(b))] = rnd.randrange(256)
        m[n] = bytes(b)
        try:
            read_xlsx(make_zip(m))
        except FormatError:
            pass


# -------------------------------------------------------------------------------------------- neutralize

DANGEROUS = ["=", "+", "-", "@", "\t", "\r", "'"]


@pytest.mark.parametrize("ch", DANGEROUS)
@pytest.mark.parametrize("rest", ["", "1", "SUM(A1)", "cmd|' /C calc'!A0", "x\ny", "ñ"])
def test_neutralize_cada_caracter_peligroso(ch: str, rest: str) -> None:
    assert neutralize(ch + rest) == "'" + ch + rest


@pytest.mark.parametrize(
    "v",
    [
        "",
        "abc",
        "1",
        "a=b",
        "a-b",
        " =1",
        "ñ=1",
        "＝1",
        "＋1",
        "−5",
        "＠x",
        "−",
        " =1",
        "0=1",
        "\n=1",
    ],
)
def test_neutralize_valores_que_no_son_formula(v: str) -> None:
    out = neutralize(v)
    assert out == v or out == "'" + v  # permitido ser conservador; nunca perder el valor
    assert out.endswith(v)


def test_neutralize_valor_negativo_legitimo_tambien_se_neutraliza() -> None:
    assert neutralize("-5") == "'-5"


def test_neutralize_ya_neutralizado_y_vacio() -> None:
    assert neutralize("") == ""
    assert neutralize("'=1") == "''=1"
    assert neutralize(neutralize("=1")).endswith("=1")


def test_neutralize_propiedad_aleatoria() -> None:
    rnd = random.Random(11)
    alphabet = "=+-@\t\r' abc1ñ＝−\n\x00​"
    for _ in range(3000):
        s = "".join(rnd.choice(alphabet) for _ in range(rnd.randint(0, 6)))
        out = neutralize(s)
        assert out.endswith(s) and len(out) - len(s) in (0, 1)
        if s and s[0] in DANGEROUS:
            assert out == "'" + s
        elif not s:
            assert out == s


def test_neutralize_texto_enorme_rapido() -> None:
    with bounded(max_mb=100, max_s=5):
        assert neutralize("=" + "x" * (20 * MB)).startswith("'=")
