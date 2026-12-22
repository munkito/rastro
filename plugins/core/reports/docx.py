"""Informe DOCX con python-docx (F4b-PLAN §1.2 y §1.3).

python-docx escapa el XML de cada texto; los caracteres de control ya llegan quitados por
`clean_text` (un NUL dejaría el documento sin abrir). La imagen va incrustada, nunca enlazada.
"""

import io
from typing import Any

from rastro_sdk.reports import ReportData, clean_text, report_writer

from ._content import Content, build

MEDIA = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
MUTED = (0x5F, 0x63, 0x68)
MARK = (0xB4, 0x23, 0x18)


def _page_field(paragraph: Any) -> None:
    """Campo PAGE de Word: el número de página lo pone el procesador de textos."""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    run = paragraph.add_run()
    for kind, text in (("begin", None), (None, "PAGE"), ("end", None)):
        if kind:
            el = OxmlElement("w:fldChar")
            el.set(qn("w:fldCharType"), kind)
        else:
            el = OxmlElement("w:instrText")
            el.set(qn("xml:space"), "preserve")
            el.text = text
        run._r.append(el)


def _table(doc: Any, head: list[str] | None, rows: list[list[str]], widths: list[float]) -> None:
    from docx.shared import Cm

    table = doc.add_table(rows=1 if head else 0, cols=len(widths))
    table.style = "Table Grid"
    for cell, text in zip(table.rows[0].cells if head else [], head or [], strict=True):
        cell.text = text
        for run in cell.paragraphs[0].runs:
            run.bold = True
    for values in rows:
        cells = table.add_row().cells
        for cell, text in zip(cells, values, strict=True):
            cell.text = text
    for i, w in enumerate(widths):
        for row in table.rows:
            row.cells[i].width = Cm(w)


def _header_footer(doc: Any, c: Content) -> None:
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Pt, RGBColor

    section = doc.sections[0]
    if c.mark:
        p = section.header.paragraphs[0]
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = p.add_run(c.mark)
        run.bold, run.font.size, run.font.color.rgb = True, Pt(8), RGBColor(*MARK)
    p = section.footer.paragraphs[0]
    run = p.add_run(f"{c.footer}    {c.t['page']} ")
    run.font.size, run.font.color.rgb = Pt(8), RGBColor(*MUTED)
    _page_field(p)


def _none(doc: Any, c: Content) -> None:
    doc.add_paragraph(c.t["none"])


def _body(doc: Any, c: Content) -> None:
    from docx.shared import Cm

    t = c.t
    doc.add_heading(c.title, level=0)
    _table(doc, None, [[k, v] for k, v in c.cover], [4.5, 12.5])
    doc.add_heading(t["summary"], level=1)
    doc.add_paragraph(f"{t['entities']}: {c.n_entities} · {t['links']}: {c.n_links}")
    _table(doc, [t["type"], t["count"]], [[n, str(k)] for n, k in c.summary], [13.0, 4.0])
    doc.add_page_break()
    if c.image:
        doc.add_heading(t["image"], level=1)
        doc.add_picture(io.BytesIO(c.image), width=Cm(17))
    doc.add_heading(t["table"], level=1)
    for g in c.groups:
        doc.add_heading(f"{g.name} ({len(g.rows)})", level=2)
        if g.show_weight:
            head = [t["value"], t["properties"], t["weight"], t["bookmark"]]
            rows = [[r.value, r.properties, r.weight, r.bookmark] for r in g.rows]
            _table(doc, head, rows, [5.5, 8.0, 1.5, 2.0])
        else:
            head = [t["value"], t["properties"], t["bookmark"]]
            rows = [[r.value, r.properties, r.bookmark] for r in g.rows]
            _table(doc, head, rows, [5.5, 9.5, 2.0])
    if not c.groups:
        _none(doc, c)
    doc.add_heading(t["notes"], level=1)
    if c.notes:
        _table(doc, [t["entity"], t["note"]], [list(n) for n in c.notes], [5.5, 11.5])
    else:
        _none(doc, c)
    doc.add_heading(t["bookmarks"], level=1)
    if c.bookmarks:
        _table(doc, [t["entity"], t["bookmark"]], [list(b) for b in c.bookmarks], [5.5, 11.5])
    else:
        _none(doc, c)
    doc.add_heading(t["provenance"], level=1)
    doc.add_paragraph(t["provenance_intro"])
    if c.provenance:
        head = [
            t["entity"],
            f"{t['source']} · {t['transform']} · {t['when']} · {t['who']}",
            f"{t['url']} · {t['sha256']}",
        ]
        rows = [
            [
                p.entity,
                "\n".join(x for x in (p.source, p.transform, p.when, p.who) if x),
                "\n".join(x for x in (p.url, p.sha256) if x),
            ]
            for p in c.provenance
        ]
        _table(doc, head, rows, [4.0, 6.0, 7.0])
    else:
        _none(doc, c)
    if c.attributions:  # F6b-1 D5
        doc.add_heading(t["attributions"], level=1)
        _table(doc, [t["source"], t["attribution"]], [list(a) for a in c.attributions], [5.0, 12.0])


@report_writer(id="core.docx", display_name="Word (DOCX)", extension=".docx", media_type=MEDIA)
def write(report: ReportData) -> bytes:
    from docx import Document

    c = build(report)
    doc = Document()
    doc.core_properties.title = c.title
    doc.core_properties.author = clean_text(report.author, 64)
    _header_footer(doc, c)
    _body(doc, c)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
