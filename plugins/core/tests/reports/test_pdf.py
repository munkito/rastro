"""Informe PDF (F4b-04 y F4b-06): contenido, idioma, marca y nada que se resuelva fuera."""

import io

import pytest
from pypdf import PdfReader
from rep_helpers import ent, report, sample_graph, writer

SPEC = writer("core.pdf")


def text_of(pdf: bytes) -> str:
    reader = PdfReader(io.BytesIO(pdf))
    return "\n".join(page.extract_text() or "" for page in reader.pages)


def test_declaracion() -> None:
    assert (SPEC.extension, SPEC.media_type) == (".pdf", "application/pdf")


def test_contenido_completo() -> None:
    pdf = SPEC.write(report())
    assert pdf.startswith(b"%PDF")
    text = text_of(pdf)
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
        "Página 1",
    ):
        assert expected in text, expected
    # lo largo puede partirse en varias líneas de su celda
    flat = "".join(text.split())
    assert "core.dns.domain_to_ipv41.0.0" in flat
    assert "ab" * 32 in flat and "https://dns.example/q?name=ejemplo.com" in flat
    reader = PdfReader(io.BytesIO(pdf))
    assert sum(len(p.images) for p in reader.pages) >= 1  # la imagen del grafo


def test_ingles_sin_marca_ni_imagen() -> None:
    text = text_of(SPEC.write(report(lang="en", classification="none", image_png=None)))
    assert "Report: Caso fraude" in text and "Entities by type" in text
    assert "CONFIDENTIAL" not in text and "INTERNAL USE" not in text


@pytest.mark.parametrize(
    "value",
    [
        '<img src="file:///etc/passwd">',
        '<link rel="stylesheet" href="http://169.254.169.254/x.css">',
        "<style>body{display:none}</style>",
        "a\x00b\x1bc",
    ],
)
def test_valor_hostil_sale_como_texto(value: str) -> None:
    g = sample_graph([ent("x", "rastro.Phrase", value, note=value)])
    text = text_of(SPEC.write(report(graph=g, image_png=None)))
    visible = value.replace("\x00", "").replace("\x1b", "")
    assert "".join(visible.split())[:16] in "".join(text.split())


def test_no_lee_ficheros_ni_red() -> None:
    fetch = SPEC.write.__globals__["_no_fetch"]
    for url in ("file:///etc/passwd", "http://169.254.169.254/", "https://example.com/x.png"):
        with pytest.raises(ValueError):
            fetch(url)


def test_peso_solo_en_tablas_con_peso() -> None:
    text = text_of(SPEC.write(report()))
    assert text.count("Peso") == 1  # la tabla de IPv4 (todo 0) va sin columna de peso
