"""Informe PDF con WeasyPrint (F4b-PLAN §1.2 y §1.3).

WeasyPrint no lee nada de fuera: su `url_fetcher` solo admite `data:` (la imagen va en línea), así
que un valor con `file://` o una URL interna no se resuelve aunque llegase a ser HTML.
"""

import base64
from typing import Any

from rastro_sdk.reports import ReportData, report_writer

from ._content import build
from ._pdf_template import CSS, HTML


def _no_fetch(url: str) -> None:
    """Toda URL que no sea `data:` es un error: ni disco ni red al componer el PDF."""
    if not url.startswith("data:"):
        raise ValueError("el informe no carga recursos externos")


def _fetcher() -> Any:
    from weasyprint.urls import URLFetcher

    class DataOnly(URLFetcher):  # type: ignore[misc]
        def fetch(self, url: str, headers: Any = None) -> Any:
            _no_fetch(url)
            return super().fetch(url, headers)

    return DataOnly(allowed_protocols=("data",), allow_redirects=False)


def render_html(report: ReportData) -> str:
    from jinja2 import Environment

    c = build(report)
    image = None
    if c.image:
        image = "data:image/png;base64," + base64.b64encode(c.image).decode("ascii")
    env = Environment(autoescape=True)
    return env.from_string(HTML).render(c=c, t=c.t, lang=report.lang, css=CSS, image=image)


@report_writer(id="core.pdf", display_name="PDF", extension=".pdf", media_type="application/pdf")
def write(report: ReportData) -> bytes:
    from weasyprint import HTML as Doc

    pdf: bytes = Doc(string=render_html(report), url_fetcher=_fetcher()).write_pdf()
    return pdf
