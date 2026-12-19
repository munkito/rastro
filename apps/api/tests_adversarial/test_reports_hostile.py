"""F4b-04 / F4b-06: contenido hostil en informes PDF y DOCX (escapado, sin red ni disco, marca por página).

Solo contrato: `docs/api/F4b.md`, `docs/REQUIREMENTS.md` (F4b-04, F4b-06) y el plan interno de F4b.
El listener escucha en 0.0.0.0 y se alcanza por la IP del puente: ninguna petición debe llegarle.
"""
# ruff: noqa: F811

import io
import re
import zipfile
from xml.etree import ElementTree

import pytest
from graph_helpers import G, add_ents, add_links, ent, lnk, uuid7
from helpers import rand_name
from report_hostile_fixtures import listener, new_graph, rcase  # noqa: F401
from report_hostile_helpers import (
    docx_body_text,
    docx_doc,
    docx_full_text,
    docx_marks,
    docx_raw_xml,
    make_report,
    no_leaks,
    pdf_pages,
    request_report,
    settle_report,
    squash,
)

CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
XML_BAD = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
MARKS = {
    ("es", "confidential"): "CONFIDENCIAL",
    ("es", "internal"): "USO INTERNO",
    ("en", "confidential"): "CONFIDENTIAL",
    ("en", "internal"): "INTERNAL USE",
}
ALL_MARKS = ("CONFIDENCIAL", "USO INTERNO", "CONFIDENTIAL", "INTERNAL USE")


def hostile_specs(base: str) -> dict:
    """Entidades hostiles: clave -> {value, note?, props?, bookmark?}."""
    return {
        "img": {"value": f'<img src="{base}/img.png"> img-ok'},
        "link": {"value": "<link rel=stylesheet href=file:///etc/passwd> link-ok"},
        "style": {"value": f"<style>@import url({base}/imp.css);</style> style-ok"},
        "table": {"value": "</td></tr></table><h1>BREAKOUT</h1> table-ok"},
        "script": {"value": "<script>document.write('XSS')</script> script-ok"},
        "file": {"value": "file:///etc/passwd file-ok"},
        "meta": {"value": "http://169.254.169.254/latest/meta-data/ meta-ok"},
        "local": {"value": f"{base}/internal-secret internal-ok"},
        "css": {"value": f"}}</style><style>body{{background:url({base}/bg.png)}} css-ok"},
        "amp": {"value": "&lt;b&gt;&amp; &#x3c;i&#x3e; %3Cb%3E {{7*7}} ${7*7} amp-ok"},
        "cdata": {"value": "]]> <![CDATA[ <!-- --> <?xml version='1.0'?> cdata-ok"},
        "long": {"value": "L" + "0123456789" * 199 + "END"},
        "props": {
            "value": "con-propiedades",
            "props": {
                "evil_prop": f'<img src="{base}/prop.png"> prop-ok',
                "evil_list": ["<b>uno</b>", "dos-ok"],
                "evil_nested": {"k": "<script>x</script> nested-ok"},
                "evil_file": "file:///etc/shadow",
            },
        },
        "note": {
            "value": "con-nota",
            "note": f'<img src="{base}/note.png"> </div></body></html> nota-ok '
            + "N" * 3000
            + "ENDNOTE",
            "bookmark": "red",
        },
        "emoji": {"value": "emoji \U0001f600\U0001f525 cjk 日本語テキスト漢字 emoji-ok"},
        "rtl": {"value": "rtl ‮evil‬ ⁦iso⁩ rtl-ok"},
        "ctl": {"value": "ctl\x01\x02\x1fX\x0b\x0c\x7f ctl-ok"},
        "nul": {"value": "nul\x00byte nul-ok", "note": "nota\x00con\x00nul ENDNUL"},
    }


def build_hostile_graph(g, base):
    """Da de alta cada entidad por separado; las que la API rechaza se omiten. Devuelve {clave: valor guardado}."""
    stored = {}
    for key, spec in hostile_specs(base).items():
        e = ent(key, "rastro.Phrase", spec["value"])
        for f in ("note", "bookmark"):
            if f in spec:
                e[f] = spec[f]
        if "props" in spec:
            e["properties"] = spec["props"]
        r = g.post(
            [
                {
                    "op_id": uuid7(),
                    "type": "add_entities",
                    "payload": {"entities": [e]},
                }
            ]
        )
        if r.status_code != 200:
            assert r.status_code == 422, f"{key}: {r.status_code} {r.text[:300]}"
            continue
        g.version = r.json()["version"]
        eid = next(x["id"] for x in r.json()["results"][0]["effects"] if x["kind"] == "id_map")
        stored[key] = eid
    ents = g.ents()
    out = {k: ents[i]["value"] for k, i in stored.items()}
    ids = list(stored.values())
    if len(ids) >= 2:
        g.ok(
            [
                add_links(
                    lnk("l1", ids[0], ids[1], label=f'<img src="{base}/label.png"> label-ok'),
                    lnk("l2", ids[1], ids[2], label="</td></tr> label2-ok"),
                )
            ]
        )
    return out


@pytest.fixture(scope="module")
def hostile_world(rcase, analyst, admin, listener):
    r = analyst.api.post(f"/api/cases/{rcase['id']}/graphs", json={"name": rand_name("hostil")})
    assert r.status_code == 201, r.text
    gid = r.json()["id"]
    g = G(analyst.api, rcase["id"], gid)
    stored = build_hostile_graph(g, listener.base)
    assert len(stored) >= 10, f"la API rechazó casi todo el contenido hostil: {sorted(stored)}"
    listener.hits.clear()
    st_pdf, f_pdf = make_report(analyst.api, gid, "core.pdf", lang="es")
    st_docx, f_docx = make_report(analyst.api, gid, "core.docx", lang="es")
    yield {
        "g": g,
        "stored": stored,
        "pdf": f_pdf.content,
        "docx": f_docx.content,
        "pdf_resp": f_pdf,
        "docx_resp": f_docx,
        "pdf_st": st_pdf,
        "docx_st": st_docx,
    }
    admin.delete(f"/api/graphs/{gid}")


def tokens(stored: dict) -> dict:
    """Texto que debe verse tal cual (sin caracteres de control) de cada entidad."""
    return {k: CTRL.sub("", v) for k, v in stored.items() if k not in ("rtl",)}


# ---------------------------------------------------------------- PDF


def test_pdf_is_valid_pdf(hostile_world):
    """F4b-04: con contenido hostil el PDF es un PDF válido y legible, con al menos una página."""
    data = hostile_world["pdf"]
    assert data.startswith(b"%PDF-"), data[:20]
    assert b"%%EOF" in data[-1100:]
    assert len(pdf_pages(data)) >= 1
    h = hostile_world["pdf_resp"].headers
    assert "pdf" in h["content-type"].lower()
    assert h.get("cache-control", "").lower().find("no-store") >= 0


def test_pdf_values_appear_as_literal_text(hostile_world):
    """F4b-06: HTML, CSS, file:// y URLs internas salen como texto literal en el PDF (escapados)."""
    full = squash("\n".join(pdf_pages(hostile_world["pdf"])))
    missing = []
    for key, v in tokens(hostile_world["stored"]).items():
        if key in ("long", "emoji", "note"):
            continue
        if squash(v) not in full:
            missing.append(key)
    assert not missing, f"no salen literales en el PDF: {missing}"


def test_pdf_html_not_interpreted(hostile_world):
    """F4b-06: `</td></tr></table><h1>` no rompe la tabla ni se interpreta; `<script>` y `<img>` quedan como texto."""
    txt = squash("\n".join(pdf_pages(hostile_world["pdf"])))
    if "table" in hostile_world["stored"]:
        assert squash("</td></tr></table><h1>BREAKOUT</h1>") in txt
    if "script" in hostile_world["stored"]:
        assert squash("<script>document.write('XSS')</script>") in txt


def test_pdf_no_fetch_of_internal_urls(hostile_world, listener):
    """F4b-06: al componer el PDF no se resuelve ninguna URL (img, link, @import, url()): el listener no recibe nada."""
    assert listener.hits == [], listener.hits


def test_pdf_no_local_file_content(hostile_world):
    """F4b-06: `file:///etc/passwd` no se lee: el contenido del fichero no aparece en el PDF."""
    txt = "\n".join(pdf_pages(hostile_world["pdf"]))
    assert "root:x:0:0" not in squash(txt) and "daemon:x:" not in squash(txt)
    assert b"root:x:0:0" not in hostile_world["pdf"]


def test_pdf_no_active_content(hostile_world):
    """F4b-06: el PDF no lleva JavaScript, acciones de lanzamiento ni ficheros incrustados ni enlaces externos."""
    raw = hostile_world["pdf"]
    for bad in (b"/JavaScript", b"/JS ", b"/Launch", b"/OpenAction", b"/EmbeddedFile", b"/AA "):
        assert bad not in raw, bad
    assert b"file:///" not in raw.replace(b"file:///etc/passwd", b"").replace(
        b"file:///etc/shadow", b""
    )
    assert b"/URI" not in raw, "no debe haber enlaces activos hacia valores de datos"


def test_pdf_cover_has_hostile_case_name_literal(hostile_world, rcase):
    """F4b-06/F4b-04: el nombre del caso con HTML sale literal en la portada, sin interpretarse."""
    txt = squash("\n".join(pdf_pages(hostile_world["pdf"])))
    assert squash(rcase["name"]) in txt


def test_pdf_cover_has_hostile_purpose_literal(hostile_world, rcase):
    """F4b-06/F4b-04: la finalidad con `<img src=...>` y `@import` sale como texto en la portada."""
    txt = squash("\n".join(pdf_pages(hostile_world["pdf"])))
    assert squash("</p></div><style>") in txt


def test_pdf_hash_header_matches(hostile_world):
    """F4b-04/F4b-05: `X-Rastro-SHA256` es la huella real del PDF descargado."""
    import hashlib

    r = hostile_world["pdf_resp"]
    assert r.headers.get("x-rastro-sha256") == hashlib.sha256(r.content).hexdigest()


# ---------------------------------------------------------------- DOCX


def test_docx_is_valid_docx(hostile_world):
    """F4b-04: con contenido hostil (NUL, control, RTL, emoji) el DOCX se abre con python-docx y es un ZIP íntegro."""
    data = hostile_world["docx"]
    assert zipfile.ZipFile(io.BytesIO(data)).testzip() is None
    assert len(docx_doc(data).paragraphs) > 0


def test_docx_no_control_chars_in_xml(hostile_world):
    """F4b-06: un NUL o un carácter de control no rompe el XML del DOCX ni queda dentro de él."""
    xml = docx_raw_xml(hostile_world["docx"])
    assert not XML_BAD.search(xml), "carácter de control en el XML del DOCX"
    import xml.dom.minidom

    z = zipfile.ZipFile(io.BytesIO(hostile_world["docx"]))
    for n in z.namelist():
        if n.endswith(".xml") or n.endswith(".rels"):
            ElementTree.fromstring(z.read(n))


def test_docx_values_appear_as_literal_text(hostile_world):
    """F4b-06: HTML, CSS, file:// y URLs internas salen literales en el DOCX (sin los caracteres de control)."""
    body = squash(docx_body_text(hostile_world["docx"]))
    missing = [
        k
        for k, v in tokens(hostile_world["stored"]).items()
        if k != "note" and squash(v) not in body
    ]
    assert not missing, f"no salen literales en el DOCX: {missing}"


def test_docx_control_chars_stripped_not_dropped(hostile_world):
    """F4b-06: el valor con caracteres de control sale sin ellos pero con el resto del texto."""
    stored = hostile_world["stored"]
    if "ctl" not in stored and "nul" not in stored:
        pytest.skip("la API rechaza los caracteres de control al guardar el valor")
    body = docx_body_text(hostile_world["docx"])
    for k, marker in (("ctl", "ctl-ok"), ("nul", "nul-ok")):
        if k in stored:
            assert marker in body, k
    assert not CTRL.search(body)


def test_docx_properties_and_notes_literal(hostile_world, listener):
    """F4b-04/F4b-06: propiedades y notas con HTML salen como texto; la nota larga puede recortarse pero no rompe nada."""
    body = squash(docx_body_text(hostile_world["docx"]))
    stored = hostile_world["stored"]
    if "props" in stored:
        for t in ("prop-ok", "dos-ok", "nested-ok", "file:///etc/shadow"):
            assert squash(t) in body, t
    if "note" in stored:
        assert "nota-ok" in body
        assert squash("</div></body></html>") in body
    assert listener.hits == []


def test_docx_long_value_complete(hostile_world):
    """F4b-04/F4b-06: un valor de 2.000 caracteres sin espacios sale entero en el DOCX."""
    if "long" not in hostile_world["stored"]:
        pytest.skip("valor largo rechazado")
    assert hostile_world["stored"]["long"] in docx_body_text(hostile_world["docx"])


def test_docx_emoji_cjk_rtl(hostile_world):
    """F4b-06: emoji, CJK y anulaciones RTL no rompen el DOCX; el texto CJK y las letras del RTL salen."""
    body = docx_body_text(hostile_world["docx"])
    if "emoji" in hostile_world["stored"]:
        assert "日本語テキスト漢字" in body
        assert "emoji-ok" in body
    if "rtl" in hostile_world["stored"]:
        assert "rtl-ok" in body and "evil" in body


def test_docx_no_external_relationships(hostile_world, listener):
    """F4b-06: el DOCX no enlaza recursos externos (ni plantillas ni imágenes remotas) ni hace peticiones."""
    xml = docx_raw_xml(hostile_world["docx"])
    assert 'TargetMode="External"' not in xml and "TargetMode='External'" not in xml
    assert "attachedTemplate" not in xml
    assert "<w:hyperlink" not in xml, "los valores no deben convertirse en hipervínculos"
    assert listener.hits == []
    z = zipfile.ZipFile(io.BytesIO(hostile_world["docx"]))
    assert not [n for n in z.namelist() if n.endswith((".bin", ".exe")) or "vbaProject" in n]
    fields = re.findall(r"<w:instrText[^>]*>([^<]*)</w:instrText>", xml)
    assert {f.strip().split()[0] for f in fields if f.strip()} <= {"PAGE", "NUMPAGES"}, fields
    assert "w:fldSimple" not in xml or 'w:instr="PAGE' in xml


def test_docx_marks_present_each_section(hostile_world):
    """F4b-04: por defecto (Confidencial) cada sección del DOCX lleva la marca en cabecera o pie."""
    marks = docx_marks(hostile_world["docx"])
    d = docx_doc(hostile_world["docx"])
    n = len(d.sections)
    assert any("CONFIDENCIAL" in m.upper() for m in marks)
    for s in d.sections:
        txt = " ".join(
            "\n".join(p.text for p in part.paragraphs) for part in (s.header, s.footer)
        ).upper()
        assert "CONFIDENCIAL" in txt, f"sección sin marca (de {n})"


# ---------------------------------------------------------------- marca de clasificación


@pytest.fixture(scope="module")
def paged_graph(rcase, analyst, admin):
    """Grafo con 220 entidades para que el PDF tenga varias páginas."""
    r = analyst.api.post(f"/api/cases/{rcase['id']}/graphs", json={"name": rand_name("pag")})
    assert r.status_code == 201, r.text
    gid = r.json()["id"]
    g = G(analyst.api, rcase["id"], gid)
    g.add(*[ent(f"e{i}", "rastro.Phrase", f"fila-{i:03d}-" + "x" * 60) for i in range(220)])
    yield g
    admin.delete(f"/api/graphs/{gid}")


@pytest.mark.parametrize(
    ("lang", "cls"),
    [("es", "confidential"), ("es", "internal"), ("en", "confidential"), ("en", "internal")],
)
def test_pdf_mark_on_every_page(paged_graph, analyst, lang, cls):
    """F4b-04: la marca de clasificación aparece en cada página del PDF, en el idioma pedido."""
    _, f = make_report(analyst.api, paged_graph.gid, "core.pdf", lang=lang, classification=cls)
    pages = pdf_pages(f.content)
    assert len(pages) >= 3, f"el PDF debería tener varias páginas, tiene {len(pages)}"
    mark = MARKS[(lang, cls)]
    bad = [i + 1 for i, p in enumerate(pages) if mark not in p.upper()]
    assert not bad, f"páginas sin la marca {mark}: {bad}"
    other = [m for m in ALL_MARKS if m != mark and m.split()[0] != mark.split()[0]]
    joined = "\n".join(pages).upper()
    assert not [m for m in other if m in joined], "marca de otro nivel/idioma presente"


@pytest.mark.parametrize("lang", ["es", "en"])
def test_pdf_classification_none_has_no_mark(paged_graph, analyst, lang):
    """F4b-04: con `none` ninguna página lleva marca (ni «Confidencial» ni «Uso interno», en ningún idioma)."""
    _, f = make_report(analyst.api, paged_graph.gid, "core.pdf", lang=lang, classification="none")
    joined = "\n".join(pdf_pages(f.content)).upper()
    for m in ALL_MARKS:
        assert m not in joined, m


def test_pdf_default_classification_is_confidential(paged_graph, analyst):
    """F4b-04: sin `classification` el valor por defecto es «Confidencial» en cada página."""
    st, f = make_report(analyst.api, paged_graph.gid, "core.pdf")
    assert st["classification"] == "confidential" and st["lang"] == "es"
    pages = pdf_pages(f.content)
    assert all("CONFIDENCIAL" in p.upper() for p in pages)


@pytest.mark.parametrize(
    ("lang", "cls"),
    [("es", "confidential"), ("es", "internal"), ("en", "confidential"), ("en", "internal")],
)
def test_docx_mark_in_header_or_footer(paged_graph, analyst, lang, cls):
    """F4b-04: la marca va en la cabecera o el pie de cada sección del DOCX, en el idioma pedido."""
    _, f = make_report(analyst.api, paged_graph.gid, "core.docx", lang=lang, classification=cls)
    d = docx_doc(f.content)
    mark = MARKS[(lang, cls)]
    for s in d.sections:
        txt = " ".join(
            "\n".join(p.text for p in part.paragraphs) for part in (s.header, s.footer)
        ).upper()
        assert mark in txt, f"sección sin {mark}: {txt[:100]!r}"


def test_docx_classification_none_has_no_mark(paged_graph, analyst):
    """F4b-04: con `none` el DOCX no lleva ninguna marca en cabeceras ni pies."""
    _, f = make_report(analyst.api, paged_graph.gid, "core.docx", lang="es", classification="none")
    joined = "\n".join(docx_marks(f.content)).upper()
    for m in ALL_MARKS:
        assert m not in joined, m


def test_lang_changes_the_document_text(paged_graph, analyst):
    """F4b-04: `lang` es/en cambia los textos fijos del informe (no solo la marca)."""
    _, es = make_report(analyst.api, paged_graph.gid, "core.docx", lang="es", classification="none")
    _, en = make_report(analyst.api, paged_graph.gid, "core.docx", lang="en", classification="none")
    a = set(re.findall(r"[A-Za-zÁÉÍÓÚáéíóúñÑ]{4,}", docx_full_text(es.content)))
    b = set(re.findall(r"[A-Za-zÁÉÍÓÚáéíóúñÑ]{4,}", docx_full_text(en.content)))
    only_es, only_en = a - b, b - a
    assert only_es and only_en, "los textos fijos son iguales en es y en"


def test_no_organization_name(paged_graph, analyst):
    """F4b-04: el informe no lleva nombre de organización (ni etiqueta de organización/empresa)."""
    for lang in ("es", "en"):
        _, f = make_report(analyst.api, paged_graph.gid, "core.docx", lang=lang)
        txt = docx_full_text(f.content).lower()
        for w in ("organización", "organizacion", "organization", "organisation", "empresa"):
            assert w not in txt, (lang, w)
        d = docx_doc(f.content)
        assert not (d.core_properties.last_modified_by or "").strip() or "@" not in (
            d.core_properties.last_modified_by
        )


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("lang", "fr"),
        ("lang", "ES"),
        ("lang", "<b>"),
        ("classification", "secret"),
        ("classification", "CONFIDENTIAL"),
        ("classification", ""),
        ("scope", "everything"),
    ],
)
def test_invalid_enums_422(paged_graph, analyst, field, value):
    """F4b-04: `lang`, `classification` y `scope` solo admiten sus valores; otro valor da 422 sin trazas."""
    r = request_report(analyst.api, paged_graph.gid, "core.pdf", **{field: value})
    assert r.status_code == 422, f"{r.status_code}: {r.text[:200]}"
    no_leaks(r.text)


def test_unknown_format_hostile_name(paged_graph, analyst):
    """F4b-04: un formato inexistente o hostil da 404 unknown_format, sin eco peligroso ni trazas."""
    for fmt in ("core.exe", "../../etc/passwd", "core.pdf; rm -rf /", "<script>"):
        r = request_report(analyst.api, paged_graph.gid, fmt)
        assert r.status_code in (404, 422), (fmt, r.status_code, r.text[:200])
        no_leaks(r.text)


# ---------------------------------------------------------------- selección


def test_selection_only_selected_and_links_among_them(new_graph, analyst):
    """F4b-04: un informe de selección contiene solo lo elegido y los enlaces entre ello (nada de lo demás)."""
    g = new_graph()
    ids, _ = g.add(
        ent("a", "rastro.Phrase", "SELA-uno"),
        ent("b", "rastro.Phrase", "SELB-dos"),
        ent("c", "rastro.Phrase", "SELC-tres"),
        ent("d", "rastro.Phrase", "SELD-cuatro-EXCLUIDA", note="NOTA-DE-D"),
    )
    g.ok(
        [
            add_links(
                lnk("ab", ids["a"], ids["b"], label="LINK-AB"),
                lnk("bc", ids["b"], ids["c"], label="LINK-BC"),
                lnk("cd", ids["c"], ids["d"], label="LINK-CD-EXCLUIDO"),
                lnk("ad", ids["a"], ids["d"], label="LINK-AD-EXCLUIDO"),
            )
        ]
    )
    sel = [ids["a"], ids["b"], ids["c"]]
    for fmt in ("core.docx", "core.pdf"):
        st, f = make_report(analyst.api, g.gid, fmt, scope="selection", entity_ids=sel)
        assert st["scope"] == "selection" and st["entities"] == 3, st
        txt = docx_full_text(f.content) if fmt == "core.docx" else "\n".join(pdf_pages(f.content))
        s = squash(txt)
        for ok in ("SELA-uno", "SELB-dos", "SELC-tres"):
            assert ok in s, (fmt, ok)
        for bad in ("SELD", "EXCLUIDA", "EXCLUIDO", "NOTA-DE-D", "cuatro"):
            assert bad not in s, (fmt, bad)


def test_selection_hostile_ids_are_rejected_not_rendered(new_graph, analyst):
    """F4b-06: ids de selección que son HTML o rutas dan 422 (sin eco ni traza), no se componen."""
    g = new_graph()
    g.add(ent("a", "rastro.Phrase", "x-uno"))
    for bad in (["<img src=x>"], ["../../etc/passwd"], [None], [1], ["a" * 5000], [[]]):
        r = request_report(analyst.api, g.gid, "core.pdf", scope="selection", entity_ids=bad)
        assert r.status_code == 422, (bad, r.status_code, r.text[:200])
        no_leaks(r.text)


# ---------------------------------------------------------------- tamaños, nombres y estrés


def test_many_long_hostile_values_complete(new_graph, analyst, listener):
    """F4b-06: 60 entidades con 2.000 caracteres hostiles cada una acaban en `done` sin red y en plazo."""
    g = new_graph()
    pat = f'<img src="{listener.base}/x.png"><style>@import url({listener.base}/y.css)</style>'
    vals = [(pat * 30)[:1990] + f"#{i:03d}" for i in range(60)]
    g.add(*[ent(f"e{i}", "rastro.Phrase", v) for i, v in enumerate(vals)])
    listener.hits.clear()
    for fmt in ("core.pdf", "core.docx"):
        st, f = make_report(analyst.api, g.gid, fmt, lang="en")
        assert st["entities"] == 60 and f.status_code == 200
    assert listener.hits == []


@pytest.mark.parametrize(
    "name",
    ['a"b<script>', "../../etc/passwd", "ñandú ☃ 日本", "x;y=z\\", "a" * 150, "%0d%0aX-Evil: 1"],
)
def test_download_headers_hostile_graph_name(new_graph, analyst, name):
    """F4b-04/F4b-06: `Content-Disposition` con el nombre de grafo hostil sigue siendo de una línea y bien formado."""
    r = analyst.api.post(f"/api/cases/{new_graph().case_id}/graphs", json={"name": name})
    if r.status_code != 201:
        assert r.status_code < 500
        pytest.skip(f"nombre rechazado al crear el grafo ({r.status_code})")
    gid = r.json()["id"]
    try:
        analyst.api.post(
            f"/api/graphs/{gid}/ops",
            json={
                "base_version": 0,
                "ops": [add_ents(ent("a", "rastro.Phrase", "h-uno"))],
            },
        )
        _, f = make_report(analyst.api, gid, "core.docx")
        cd = f.headers["content-disposition"]
        assert cd.isascii() and "\r" not in cd and "\n" not in cd, repr(cd)
        m = re.fullmatch(r'attachment; filename="([^"\\]*)"(;.*)?', cd)
        assert m, cd
        assert "/" not in m.group(1) and ".." not in m.group(1), cd
        assert "x-evil" not in {k.lower() for k in f.headers}
    finally:
        analyst.api.delete(f"/api/graphs/{gid}")


def test_state_not_in_error_message(new_graph, analyst):
    """F4b-06: el campo `error` de un informe fallido (si lo hubiera) no lleva trazas ni rutas."""
    g = new_graph()
    g.add(ent("a", "rastro.Phrase", "<b>e</b>"))
    st, r = settle_report(analyst.api, g.gid, "core.pdf")
    assert st is not None and st["status"] == "done", (st, r.text[:200])
    no_leaks(str(st.get("error")))
