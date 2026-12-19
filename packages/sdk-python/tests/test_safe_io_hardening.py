"""Auditoría F4/F22: entradas ZIP con nombre de directorio y neutralización de fórmulas."""

import io
import zipfile

import pytest
from test_safe_io import make_xlsx

from rastro_sdk.safe_io import FormatError, neutralize, open_zip, read_xlsx, un_neutralize


def _with_dir_entry(base: bytes, name: str, body: bytes) -> bytes:
    src = zipfile.ZipFile(io.BytesIO(base))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as out:
        for info in src.infolist():
            out.writestr(info, src.read(info))
        out.writestr(zipfile.ZipInfo(name), body, zipfile.ZIP_DEFLATED)
    return buf.getvalue()


def test_entrada_de_directorio_con_datos_pasa_por_los_topes() -> None:
    data = _with_dir_entry(make_xlsx({"U": [["a"]]}), "xl/s/", b"A" * (5 * 1024 * 1024))
    z = open_zip(data)
    assert "xl/s/" in z.names()
    with pytest.raises(FormatError) as exc:
        z.read("xl/s/")
    assert exc.value.code == "zip_bomb"


def test_xlsx_con_bomba_en_entrada_de_directorio_se_rechaza() -> None:
    data = _with_dir_entry(make_xlsx({"U": [["a"]]}), "xl/s/", b"A" * (5 * 1024 * 1024))
    with pytest.raises(FormatError):
        read_xlsx(data)


def test_directorio_vacio_sigue_valiendo() -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("carpeta/", b"")
        z.writestr("carpeta/a.txt", b"hola")
    assert open_zip(buf.getvalue()).names() == ["carpeta/a.txt"]


@pytest.mark.parametrize(
    "cell",
    [
        "x;=cmd|' /C calc'!A0;y",
        "ok\n=HYPERLINK(C5&C6)",
        "ok\r+1",
        "ok;\t=1",
        "\uff1d1+1",
        "a;\uff20SUM(1)",
        "x;'=y",
    ],
)
def test_neutraliza_tramos_tras_separador_o_salto(cell: str) -> None:
    out = neutralize(cell)
    assert out == "'" + cell
    assert un_neutralize(out) == cell


@pytest.mark.parametrize("cell", ["a;b", "a\nb", "1-2;3+4", "a;b=c", "", "a'b", "x;y\nz"])
def test_no_toca_lo_inofensivo(cell: str) -> None:
    assert neutralize(cell) == cell
