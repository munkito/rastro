"""Sección final «Fuentes y atribuciones» de los informes PDF y DOCX (F6b-1 D5)."""

from rep_helpers import report, writer
from test_docx import all_text
from test_pdf import text_of

ATTR = [
    {"source": "BOE", "text": "Fuente: Agencia Estatal Boletín Oficial del Estado"},
    {"source": "OSV", "text": "Datos de OSV · Licencia del registro: CC-BY-4.0"},
]


def test_docx_has_attributions() -> None:
    text = all_text(writer("core.docx").write(report(attributions=ATTR)))
    assert "Fuentes y atribuciones" in text
    assert "Agencia Estatal Boletín Oficial del Estado" in text and "CC-BY-4.0" in text


def test_pdf_has_attributions_in_english() -> None:
    text = text_of(writer("core.pdf").write(report(attributions=ATTR, lang="en")))
    assert "Sources and attributions" in text and "CC-BY-4.0" in text


def test_no_attributions_no_section() -> None:
    text = all_text(writer("core.docx").write(report()))
    assert "Fuentes y atribuciones" not in text


def test_control_characters_are_removed() -> None:
    bad = [{"source": "X\x00", "text": "a\x01b"}]
    text = all_text(writer("core.docx").write(report(attributions=bad)))
    assert "ab" in text
