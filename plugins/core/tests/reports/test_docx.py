"""Informe DOCX (F4b-04 y F4b-06): contenido, idioma, marca, imagen y valores hostiles."""

import io
import zipfile

import pytest
from docx import Document
from rep_helpers import ent, report, sample_graph, writer

SPEC = writer("core.docx")
MEDIA = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def all_text(data: bytes) -> str:
    doc = Document(io.BytesIO(data))
    parts = [p.text for p in doc.paragraphs]
    for table in doc.tables:
        for row in table.rows:
            parts.extend(cell.text for cell in row.cells)
    for section in doc.sections:
        parts.extend(p.text for p in section.header.paragraphs)
        parts.extend(p.text for p in section.footer.paragraphs)
    return "\n".join(parts)


def test_declaracion() -> None:
    assert (SPEC.extension, SPEC.media_type) == (".docx", MEDIA)


def test_contenido_completo() -> None:
    data = SPEC.write(report())
    text = all_text(data)
    for expected in (
        "Informe: Caso fraude",
        "Investigar un fraude",
        "Interés legítimo",
        "CONFIDENCIAL",
        "Entidades por tipo",
        "ejemplo.com",
        "registrar: ACME",
        "Dominio principal ñ",
        "rojo",
        "core.dns.domain_to_ipv4 1.0.0",
        "ab" * 32,
        "https://dns.example/q?name=ejemplo.com",
        "Caso fraude · 2026-12-19",
    ):
        assert expected in text, expected
    doc = Document(io.BytesIO(data))
    assert len(doc.inline_shapes) == 1  # la imagen del grafo
    footer_xml = doc.sections[0].footer._element.xml
    assert "PAGE" in footer_xml  # número de página como campo


def test_ingles_sin_marca_ni_imagen() -> None:
    data = SPEC.write(report(lang="en", classification="none", image_png=None))
    text = all_text(data)
    assert "Report: Caso fraude" in text and "Entities by type" in text
    assert "CONFIDENTIAL" not in text and "INTERNAL USE" not in text
    assert len(Document(io.BytesIO(data)).inline_shapes) == 0


@pytest.mark.parametrize(
    "value",
    ["<w:t>inyectado</w:t>", "]]><x/>", "a\x00b\x1bc\x0bd", '=HYPERLINK("http://x")'],
)
def test_valor_hostil_sale_como_texto(value: str) -> None:
    g = sample_graph([ent("x", "rastro.Phrase", value, note=value)])
    data = SPEC.write(report(graph=g, image_png=None))
    shown = "".join(ch for ch in value if ch >= " ")
    assert shown in all_text(data)
    with zipfile.ZipFile(io.BytesIO(data)) as z:  # ningún fichero extra ni XML roto
        assert "word/document.xml" in z.namelist()
        assert b"<x/>" not in z.read("word/document.xml")


def test_peso_solo_en_tablas_con_peso() -> None:
    text = all_text(SPEC.write(report()))
    assert text.count("Peso") == 1  # la tabla de IPv4 (todo 0) va sin columna de peso


@pytest.mark.parametrize("bad", ["\ufffe", "\uffff", "\ud800"])
def test_no_caracteres_xml_no_rompen_el_docx(bad: str) -> None:
    g = sample_graph([ent("x", "rastro.Phrase", f"a{bad}b", note=f"n{bad}")])
    data = SPEC.write(report(graph=g, image_png=None, author=f"yo{bad}"))
    assert "ab" in all_text(data)
