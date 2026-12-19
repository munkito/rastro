"""Defensas comunes de los formatos (F4a-PLAN §1.5): ZIP, XML, CSV, XLSX y fórmulas."""

import io
import zipfile

import pytest

from rastro_sdk.safe_io import (
    FormatError,
    Limits,
    neutralize,
    open_zip,
    parse_xml,
    read_csv,
    read_xlsx,
)


def make_zip(files: dict[str, bytes], *, symlink: str | None = None) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, body in files.items():
            z.writestr(name, body)
        if symlink:
            info = zipfile.ZipInfo(symlink)
            info.external_attr = 0o120777 << 16  # enlace simbólico de Unix
            z.writestr(info, "/etc/passwd")
    return buf.getvalue()


# --- ZIP -------------------------------------------------------------------------------------


def test_zip_lee_un_fichero_normal() -> None:
    z = open_zip(make_zip({"a/b.txt": b"hola"}))
    assert z.names() == ["a/b.txt"]
    assert z.read("a/b.txt") == b"hola"


@pytest.mark.parametrize("bad", ["../x", "/etc/x", "a/../../x", "a\\..\\x", "C:/x"])
def test_zip_rechaza_rutas_que_salen(bad: str) -> None:
    with pytest.raises(FormatError) as exc:
        open_zip(make_zip({bad: b"x"}))
    assert exc.value.code == "zip_path"


def test_zip_rechaza_enlaces_simbolicos() -> None:
    with pytest.raises(FormatError) as exc:
        open_zip(make_zip({"a.txt": b"x"}, symlink="link"))
    assert exc.value.code == "zip_link"


def test_zip_rechaza_demasiados_ficheros() -> None:
    lim = Limits(zip_max_files=3)
    with pytest.raises(FormatError) as exc:
        open_zip(make_zip({f"f{i}": b"x" for i in range(4)}), lim)
    assert exc.value.code == "zip_too_many"


def test_zip_bomba_por_proporcion() -> None:
    data = make_zip({"bomba.txt": b"0" * 5_000_000})
    with pytest.raises(FormatError) as exc:
        open_zip(data).read("bomba.txt")
    assert exc.value.code == "zip_bomb"


def test_zip_tope_total_descomprimido() -> None:
    lim = Limits(zip_max_total=1000, zip_max_ratio=10_000)
    z = open_zip(make_zip({"a.txt": b"x" * 600, "b.txt": b"y" * 600}), lim)
    z.read("a.txt")
    with pytest.raises(FormatError) as exc:
        z.read("b.txt")
    assert exc.value.code == "zip_bomb"


def test_zip_cabecera_que_miente_sobre_el_tamano() -> None:
    data = bytearray(make_zip({"a.txt": b"x" * 5000}))
    # el tamaño declarado en la cabecera central (offset +24 del registro) pasa a 10 bytes
    cd = data.rfind(b"PK\x01\x02")
    data[cd + 24 : cd + 28] = (10).to_bytes(4, "little")
    with pytest.raises(FormatError) as exc:
        open_zip(bytes(data)).read("a.txt")
    assert exc.value.code in {"zip_bomb", "zip_invalid"}


def test_zip_que_no_es_zip() -> None:
    with pytest.raises(FormatError) as exc:
        open_zip(b"esto no es un zip")
    assert exc.value.code == "zip_invalid"


def test_zip_nombre_inexistente() -> None:
    with pytest.raises(FormatError) as exc:
        open_zip(make_zip({"a": b"x"})).read("b")
    assert exc.value.code == "zip_missing"


# --- XML -------------------------------------------------------------------------------------


def test_xml_normal() -> None:
    root = parse_xml(b"<a><b x='1'/></a>")
    assert root.tag == "a"
    assert root[0].get("x") == "1"


@pytest.mark.parametrize(
    "doc",
    [
        b'<!DOCTYPE a [<!ENTITY e SYSTEM "file:///etc/passwd">]><a>&e;</a>',
        b'<!DOCTYPE a [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;&a;&a;">]><a>&b;</a>',
        b'<!DOCTYPE a SYSTEM "http://example.com/a.dtd"><a/>',
    ],
)
def test_xml_rechaza_dtd_y_entidades(doc: bytes) -> None:
    with pytest.raises(FormatError) as exc:
        parse_xml(doc)
    assert exc.value.code == "xml_forbidden"


def test_xml_mal_formado() -> None:
    with pytest.raises(FormatError) as exc:
        parse_xml(b"<a><b></a>")
    assert exc.value.code == "xml_invalid"


# --- CSV -------------------------------------------------------------------------------------


def test_csv_detecta_separador_y_latin1() -> None:
    table = read_csv("nombre;dominio\nPeña;peña.es\n".encode("latin-1"))
    assert table.delimiter == ";"
    assert table.encoding == "latin-1"
    assert table.rows == [["nombre", "dominio"], ["Peña", "peña.es"]]


def test_csv_utf8_con_bom_y_tabulador() -> None:
    table = read_csv("\ufeffa\tb\n1\t2\n".encode())
    assert table.delimiter == "\t"
    assert table.rows[0] == ["a", "b"]


def test_csv_demasiadas_columnas() -> None:
    with pytest.raises(FormatError) as exc:
        read_csv((",".join(["x"] * 1001) + "\n").encode())
    assert exc.value.code == "too_many_columns"


def test_csv_celda_demasiado_larga() -> None:
    with pytest.raises(FormatError) as exc:
        read_csv(b"a\n" + b"x" * 32_769 + b"\n")
    assert exc.value.code == "cell_too_long"


def test_csv_demasiadas_filas() -> None:
    with pytest.raises(FormatError) as exc:
        read_csv(b"a\n" + b"1\n" * 11, Limits(max_rows=10))
    assert exc.value.code == "too_many_rows"


def test_csv_preview_corta_sin_leer_todo() -> None:
    table = read_csv(b"a\n" + b"1\n" * 500, max_rows=21)
    assert len(table.rows) == 21
    assert table.truncated


# --- XLSX ------------------------------------------------------------------------------------


def make_xlsx(sheets: dict[str, list[list[object]]]) -> bytes:
    from openpyxl import Workbook

    wb = Workbook()
    wb.remove(wb.active)  # type: ignore[arg-type]
    for name, rows in sheets.items():
        ws = wb.create_sheet(name)
        for r in rows:
            ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_xlsx_lee_la_hoja_pedida() -> None:
    data = make_xlsx({"Uno": [["a", "b"], [1, "x"]], "Dos": [["c"], ["y"]]})
    book = read_xlsx(data, sheet="Dos")
    assert book.sheets == ["Uno", "Dos"]
    assert book.rows == [["c"], ["y"]]
    assert read_xlsx(data).rows == [["a", "b"], ["1", "x"]]


def test_xlsx_hoja_inexistente() -> None:
    with pytest.raises(FormatError) as exc:
        read_xlsx(make_xlsx({"Uno": [["a"]]}), sheet="Otra")
    assert exc.value.code == "sheet_missing"


def test_xlsx_con_xml_peligroso() -> None:
    good = make_xlsx({"Uno": [["a"]]})
    src = zipfile.ZipFile(io.BytesIO(good))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as out:
        for info in src.infolist():
            body = src.read(info)
            if info.filename == "xl/workbook.xml":
                body = b'<!DOCTYPE a [<!ENTITY e SYSTEM "file:///etc/passwd">]>' + body
            out.writestr(info.filename, body)
    with pytest.raises(FormatError):
        read_xlsx(buf.getvalue())


# --- Fórmulas --------------------------------------------------------------------------------


@pytest.mark.parametrize("cell", ["=1+1", "+1", "-5", "@SUM(A1)", "\tx", "\rx", "'=x", "'texto"])
def test_neutraliza_formulas(cell: str) -> None:
    assert neutralize(cell) == "'" + cell


@pytest.mark.parametrize("cell", ["normal", "", "a=b", "1-2"])
def test_deja_lo_demas(cell: str) -> None:
    assert neutralize(cell) == cell
