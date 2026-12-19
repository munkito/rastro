"""Auditoría de F4a (F1): openpyxl busca las partes por [Content_Types].xml, con cualquier
nombre. Los topes de descompresión y el veto a DTD valen para todas las partes del XLSX."""

import io
import re
import zipfile

import pytest
from test_safe_io import make_xlsx

from rastro_sdk.safe_io import FormatError, read_xlsx

WB = {"xl/workbook.xml": "xl/wb.bin", "xl/_rels/workbook.xml.rels": "xl/_rels/wb.bin.rels"}


def rewrite(data: bytes, rename: dict[str, str], extra: dict[str, bytes] | None = None) -> bytes:
    """Copia el XLSX renombrando partes (y sus referencias) y añadiendo otras."""
    src = zipfile.ZipFile(io.BytesIO(data))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as out:
        for info in src.infolist():
            body = src.read(info)
            for old, new in rename.items():
                body = body.replace(old.encode(), new.encode())
                body = body.replace(old.split("/", 1)[1].encode(), new.split("/", 1)[1].encode())
            out.writestr(rename.get(info.filename, info.filename), body)
        for name, body in (extra or {}).items():
            out.writestr(name, body)
    return buf.getvalue()


def test_parte_con_otro_nombre_sigue_funcionando() -> None:
    data = rewrite(make_xlsx({"Uno": [["a", "b"]]}), WB)
    assert "xl/wb.bin" in zipfile.ZipFile(io.BytesIO(data)).namelist()
    assert read_xlsx(data).rows == [["a", "b"]]


def test_bomba_en_una_parte_que_no_acaba_en_xml() -> None:
    """El libro como `xl/wb.bin`, con 30 MiB de espacios al final (se comprime ~1000:1)."""
    data = rewrite(make_xlsx({"Uno": [["a"]]}), WB)
    src = zipfile.ZipFile(io.BytesIO(data))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as out:
        for info in src.infolist():
            body = src.read(info)
            out.writestr(
                info.filename,
                body + b" " * (30 * 1024 * 1024) if info.filename == "xl/wb.bin" else body,
            )
    with pytest.raises(FormatError) as exc:
        read_xlsx(buf.getvalue())
    assert exc.value.code == "zip_bomb"


def test_bomba_en_cualquier_otra_parte() -> None:
    data = rewrite(make_xlsx({"Uno": [["a"]]}), {}, {"xl/media/x.bin": b"\0" * (30 * 1024 * 1024)})
    with pytest.raises(FormatError) as exc:
        read_xlsx(data)
    assert exc.value.code == "zip_bomb"


def test_dtd_en_una_parte_que_no_acaba_en_xml() -> None:
    data = rewrite(make_xlsx({"Uno": [["a"]]}), WB)
    src = zipfile.ZipFile(io.BytesIO(data))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as out:
        for info in src.infolist():
            body = src.read(info)
            if info.filename == "xl/wb.bin":
                body = re.sub(
                    rb"^(<\?xml[^>]*\?>)?", rb'\1<!DOCTYPE a [<!ENTITY e "x">]>', body, count=1
                )
            out.writestr(info.filename, body)
    with pytest.raises(FormatError) as exc:
        read_xlsx(buf.getvalue())
    assert exc.value.code == "xml_forbidden"
