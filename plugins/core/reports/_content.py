"""Lo que lleva un informe, en orden y ya en texto, común al PDF y al DOCX (F4b-PLAN §1.2).

Todo valor pasa por `clean_text`: sin caracteres de control y recortado. Los generadores solo dan
formato; nunca interpretan un valor como HTML, CSS ni XML.
"""

from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from rastro_sdk.reports import ReportData, clean_text

TEXTS: dict[str, dict[str, str]] = {
    "es": {
        "title": "Informe: {case}",
        "purpose": "Finalidad",
        "legal_basis": "Base jurídica",
        "review_at": "Revisión",
        "owner": "Responsable",
        "graph": "Grafo",
        "scope": "Alcance",
        "scope_graph": "Grafo completo",
        "scope_selection": "Selección",
        "author": "Autor",
        "generated_at": "Generado",
        "mark_internal": "USO INTERNO",
        "mark_confidential": "CONFIDENCIAL",
        "summary": "Resumen",
        "entities": "Entidades",
        "links": "Enlaces",
        "type": "Tipo",
        "count": "Número",
        "image": "Imagen del grafo",
        "table": "Entidades por tipo",
        "value": "Valor",
        "properties": "Propiedades",
        "weight": "Peso",
        "bookmark": "Marcador",
        "notes": "Notas",
        "note": "Nota",
        "bookmarks": "Marcadores",
        "provenance": "Anexo: procedencia (cadena de custodia)",
        "provenance_intro": (
            "Origen de cada dato: fuente, consulta y versión, fecha, quién la ejecutó, URL y "
            "huella SHA-256 de la respuesta en bruto. El informe no incluye las respuestas."
        ),
        "entity": "Entidad",
        "source": "Fuente",
        "transform": "Consulta",
        "when": "Fecha",
        "who": "Quién",
        "url": "URL",
        "sha256": "SHA-256",
        "attributions": "Fuentes y atribuciones",
        "attribution": "Atribución",
        "page": "Página",
        "none": "Nada que mostrar.",
        "red": "rojo",
        "orange": "naranja",
        "yellow": "amarillo",
        "green": "verde",
        "blue": "azul",
        "purple": "morado",
    },
    "en": {
        "title": "Report: {case}",
        "purpose": "Purpose",
        "legal_basis": "Legal basis",
        "review_at": "Review",
        "owner": "Owner",
        "graph": "Graph",
        "scope": "Scope",
        "scope_graph": "Whole graph",
        "scope_selection": "Selection",
        "author": "Author",
        "generated_at": "Generated",
        "mark_internal": "INTERNAL USE",
        "mark_confidential": "CONFIDENTIAL",
        "summary": "Summary",
        "entities": "Entities",
        "links": "Links",
        "type": "Type",
        "count": "Count",
        "image": "Graph image",
        "table": "Entities by type",
        "value": "Value",
        "properties": "Properties",
        "weight": "Weight",
        "bookmark": "Bookmark",
        "notes": "Notes",
        "note": "Note",
        "bookmarks": "Bookmarks",
        "provenance": "Annex: provenance (chain of custody)",
        "provenance_intro": (
            "Origin of each item: source, query and version, date, who ran it, URL and SHA-256 "
            "fingerprint of the raw response. The report does not include the responses."
        ),
        "entity": "Entity",
        "source": "Source",
        "transform": "Query",
        "when": "Date",
        "attributions": "Sources and attributions",
        "attribution": "Attribution",
        "who": "Who",
        "url": "URL",
        "sha256": "SHA-256",
        "page": "Page",
        "none": "Nothing to show.",
        "red": "red",
        "orange": "orange",
        "yellow": "yellow",
        "green": "green",
        "blue": "blue",
        "purple": "purple",
    },
}


@dataclass
class Row:
    value: str
    properties: str
    weight: str
    bookmark: str


@dataclass
class Group:
    name: str
    rows: list[Row] = field(default_factory=list)

    @property
    def show_weight(self) -> bool:
        """Sin peso en ninguna fila, la columna sobra."""
        return any(r.weight not in ("", "0") for r in self.rows)


@dataclass
class ProvRow:
    entity: str
    source: str
    transform: str
    when: str
    who: str
    url: str
    sha256: str


@dataclass
class Content:
    t: dict[str, str]
    title: str
    mark: str
    footer: str
    cover: list[tuple[str, str]]
    summary: list[tuple[str, int]]
    n_entities: int
    n_links: int
    image: bytes | None
    groups: list[Group]
    notes: list[tuple[str, str]]
    bookmarks: list[tuple[str, str]]
    provenance: list[ProvRow]
    # F6b-1 D5: (fuente, texto) de la sección final «Fuentes y atribuciones»
    attributions: list[tuple[str, str]] = field(default_factory=list)


def _prop(v: Any) -> str:
    if isinstance(v, list | tuple):
        return ", ".join(_prop(x) for x in v)
    if isinstance(v, bool):
        return "true" if v else "false"
    return clean_text(v, 500)


def _props(props: Any, main: Any = None) -> str:
    """Las propiedades, sin la principal del tipo: esa ya es el valor de la fila."""
    if not isinstance(props, dict):
        return ""
    keys = sorted((k for k in props if k != main), key=str)
    return clean_text("; ".join(f"{k}: {_prop(props[k])}" for k in keys))


def when(value: Any, lang: str) -> str:
    """Fecha ISO en UTC y a minutos («19/12/2026 20:09 UTC»); si no lo es, limpia y tal cual."""
    text = clean_text(value, 40)
    try:
        d = datetime.fromisoformat(text)
    except ValueError:
        return text
    if d.tzinfo is not None:
        d = d.astimezone(UTC)
    return d.strftime("%d/%m/%Y %H:%M UTC" if lang == "es" else "%Y-%m-%d %H:%M UTC")


def build(report: ReportData) -> Content:
    t = TEXTS[report.lang]
    g = report.graph
    case = report.case

    def type_name(tid: str) -> str:
        return clean_text((g.types.get(tid) or {}).get("display_name") or tid, 200)

    def mark_name(b: Any) -> str:
        return t.get(str(b), clean_text(b, 50)) if b else ""

    ents = sorted(
        g.entities, key=lambda e: (type_name(e.get("type_id", "")), str(e.get("value", "")))
    )
    counts = Counter(type_name(e.get("type_id", "")) for e in ents)
    groups: dict[str, Group] = {}
    notes: list[tuple[str, str]] = []
    marks: list[tuple[str, str]] = []
    prov: list[ProvRow] = []
    for e in ents:
        value = clean_text(e.get("value"))
        tid = e.get("type_id", "")
        name = type_name(tid)
        weight = e.get("weight") or 0
        groups.setdefault(name, Group(name)).rows.append(
            Row(
                value,
                _props(e.get("properties"), (g.types.get(tid) or {}).get("value_property")),
                str(weight),
                mark_name(e.get("bookmark")),
            )
        )
        if note := clean_text(e.get("note")):
            notes.append((value, note))
        if e.get("bookmark"):
            marks.append((value, mark_name(e.get("bookmark"))))
        for ref in e.get("provenance") or []:
            # el motor guarda registros (dict con `id`); se admiten también los ids sueltos
            inline = ref if isinstance(ref, dict) else None
            pid = inline.get("id") if inline is not None else ref
            p = g.provenance.get(str(pid)) or inline
            if not p:
                continue
            transform = " ".join(
                x for x in (p.get("transform_id"), p.get("transform_version")) if x
            )
            prov.append(
                ProvRow(
                    entity=value,
                    source=clean_text(p.get("source_name"), 200),
                    transform=clean_text(transform, 250),
                    when=when(p.get("executed_at"), report.lang),
                    who=clean_text(p.get("executed_by"), 64),
                    url=clean_text(p.get("source_url"), 500),
                    sha256=clean_text(p.get("raw_response_sha256"), 64),
                )
            )
    case_name = clean_text(case.get("name"), 200)
    generated = when(report.generated_at, report.lang)
    cover = [
        (t["purpose"], clean_text(case.get("purpose"))),
        (t["legal_basis"], clean_text(case.get("legal_basis"))),
        (t["review_at"], clean_text(case.get("review_at"), 40)),
        (t["owner"], clean_text(case.get("owner"), 64)),
        (t["graph"], clean_text(g.name, 200)),
        (t["scope"], t[f"scope_{report.scope}"]),
        (t["author"], clean_text(report.author, 64)),
        (t["generated_at"], generated),
    ]
    mark = "" if report.classification == "none" else t[f"mark_{report.classification}"]
    return Content(
        t=t,
        title=t["title"].format(case=case_name),
        mark=mark,
        footer=f"{case_name} · {clean_text(report.generated_at, 40)[:10]}",
        cover=[(k, v) for k, v in cover if v],
        summary=sorted(counts.items()),
        n_entities=len(ents),
        n_links=len(g.links),
        image=report.image_png,
        groups=list(groups.values()),
        notes=notes,
        bookmarks=marks,
        provenance=prov,
        attributions=[
            (clean_text(a["source"], 200), clean_text(a["text"], 500)) for a in report.attributions
        ],
    )
