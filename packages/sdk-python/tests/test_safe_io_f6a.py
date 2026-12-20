"""F6 (hallazgos F1, F3, F9, F10, F19, F36, F37): topes que se miden ANTES de reservar memoria."""

import io
import struct
import zipfile

import pytest
from test_safe_io import make_xlsx, make_zip

from rastro_sdk import safe_guard
from rastro_sdk.safe_io import FormatError, Limits, open_zip, parse_xml, read_csv, read_xlsx


def _method_zip(method: int) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", method) as z:
        z.writestr("a.txt", b"0" * 1000)
    return buf.getvalue()


@pytest.mark.parametrize("method", [zipfile.ZIP_BZIP2, zipfile.ZIP_LZMA])
def test_f6sec_f3_metodo_de_compresion_no_admitido(method: int) -> None:
    with pytest.raises(FormatError) as exc:
        open_zip(_method_zip(method))
    assert exc.value.code == "zip_method"


@pytest.mark.parametrize("method", [zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED])
def test_f6sec_f3_stored_y_deflated_siguen_valiendo(method: int) -> None:
    assert open_zip(_method_zip(method)).read("a.txt") == b"0" * 1000


def _forge_count(data: bytes, count: int) -> bytes:
    """El mismo ZIP con el contador de entradas del EOCD cambiado."""
    pos = data.rfind(b"PK\x05\x06")
    return data[: pos + 8] + struct.pack("<HH", count, count) + data[pos + 12 :]


def test_f6sec_f9_cuenta_del_eocd_se_mide_antes_de_zipfile(monkeypatch: pytest.MonkeyPatch) -> None:
    data = _forge_count(make_zip({"a": b"x"}), 60_000)

    def boom(*a: object, **k: object) -> None:
        raise AssertionError("zipfile.ZipFile no debe llegar a ejecutarse")

    monkeypatch.setattr(zipfile, "ZipFile", boom)
    with pytest.raises(FormatError) as exc:
        open_zip(data, Limits(zip_max_files=100))
    assert exc.value.code == "zip_too_many"


def test_f6sec_f9_tamano_del_directorio_central() -> None:
    data = make_zip({f"f{i}": b"x" for i in range(5)})
    pos = data.rfind(b"PK\x05\x06")
    big = data[: pos + 12] + struct.pack("<I", 50 * 1024 * 1024) + data[pos + 16 :]
    with pytest.raises(FormatError) as exc:
        open_zip(big, Limits(zip_max_files=100))
    assert exc.value.code == "zip_too_many"


def test_f6sec_f9_zip64_cuenta() -> None:
    body = make_zip({"a": b"x"})
    pos = body.rfind(b"PK\x05\x06")
    z64 = struct.pack("<4sQHHIIQQQQ", b"PK\x06\x06", 44, 45, 45, 0, 0, 9999, 9999, 46, 0)
    loc = struct.pack("<4sIQI", b"PK\x06\x07", 0, pos, 1)
    eocd = body[pos:]
    eocd = eocd[:8] + struct.pack("<HH", 0xFFFF, 0xFFFF) + eocd[12:]
    with pytest.raises(FormatError) as exc:
        open_zip(body[:pos] + z64 + loc + eocd, Limits(zip_max_files=100))
    assert exc.value.code == "zip_too_many"


def test_f6sec_f36_muchos_atributos_en_una_etiqueta() -> None:
    attrs = b" ".join(b'a%d=""' % i for i in range(60))
    with pytest.raises(FormatError) as exc:
        safe_guard.check_xml_budget(b"<r " + attrs + b"/>", max_tag_attrs=50)
    assert exc.value.code == "xml_too_big"
    # un '>' dentro de un valor no esconde atributos
    with pytest.raises(FormatError):
        safe_guard.check_xml_budget(b'<r x=">" ' + attrs + b"/>", max_tag_attrs=50)


def test_f6sec_f36_total_de_atributos() -> None:
    doc = b"<r>" + b'<e a="1" b="2"/>' * 30 + b"</r>"
    with pytest.raises(FormatError) as exc:
        safe_guard.check_xml_budget(doc, max_attrs=50)
    assert exc.value.code == "xml_too_big"


def test_f6sec_f36_parse_xml_aplica_el_tope(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(safe_guard, "MAX_TAG_ATTRS", 5)
    attrs = b" ".join(b'a%d=""' % i for i in range(10))
    with pytest.raises(FormatError) as exc:
        parse_xml(b"<r " + attrs + b"/>")
    assert exc.value.code == "xml_too_big"
    assert parse_xml(b'<r a="1"/>').get("a") == "1"


def test_f6sec_f10_xlsx_hoja_con_fila_gigante(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(safe_guard, "XLSX_MAX_CELLS_PER_ROW", 20)
    data = make_xlsx({"Uno": [["x"] * 50]})
    with pytest.raises(FormatError) as exc:
        read_xlsx(data)
    assert exc.value.code == "too_many_columns"


def test_f6sec_f1_xlsx_cadenas_compartidas_con_tope(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(safe_guard, "XLSX_MAX_ELEMENTS", 40)
    data = make_xlsx({"Uno": [[f"s{i}"] for i in range(50)]})
    with pytest.raises(FormatError) as exc:
        read_xlsx(data)
    assert exc.value.code == "xml_too_big"


def test_f6sec_f1_xlsx_normal_sigue_leyendose() -> None:
    assert read_xlsx(make_xlsx({"Uno": [["a", "b"], ["c", "d"]]})).rows == [["a", "b"], ["c", "d"]]


def test_f6sec_f19_linea_con_demasiados_separadores() -> None:
    lim = Limits(max_columns=5)  # tope de línea = max_columns * 100
    with pytest.raises(FormatError) as exc:
        read_csv(b"a" + b"," * 600 + b"\n", lim)
    assert exc.value.code == "too_many_columns"


def test_f6sec_f19_csv_normal_con_comas_entrecomilladas() -> None:
    assert read_csv(b'"a,b,c",d\n').rows == [["a,b,c", "d"]]
