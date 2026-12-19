"""Auditoría F22: el CSV exportado entrecomilla todo y neutraliza tramos tras `;` o salto."""

import io
import zipfile

from fmt_helpers import ent, exporter, graph_with, importer, src

EVIL = "x;=cmd|' /C calc'!A0;y"
VALUES = [EVIL, "t\n=1+1"]


def _export() -> bytes:
    return exporter("core.csv").write(graph_with([ent(f"e{i}", v) for i, v in enumerate(VALUES)]))


def test_exporta_entrecomillado_y_neutralizado() -> None:
    z = zipfile.ZipFile(io.BytesIO(_export()))
    text = z.read("entities.csv").decode("utf-8-sig")
    assert text.splitlines()[1].startswith('"e0"')  # todo entrecomillado: `;` no parte la celda
    assert "\"'x;=cmd" in text and "\"'t\n=1+1" in text


def test_ida_y_vuelta_conserva_el_valor() -> None:
    out = importer("core.csv_pair").parse(src(_export(), "g.zip"))
    assert [e.value for e in out.entities] == VALUES
