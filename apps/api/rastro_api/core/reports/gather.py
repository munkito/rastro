"""Reúne lo que necesita un generador de informe (`ReportData`) desde la BD (F4b-PLAN §1.2)."""

import uuid
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Text, cast, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.catalog.service import CatalogService
from rastro_api.core.graph.model import ts
from rastro_api.core.imports.export import RASTRO_VERSION
from rastro_api.core.imports.export import record_of as provenance_record
from rastro_api.core.reports import jobs
from rastro_api.db.graph_models import Entity, Link, Provenance
from rastro_api.db.models import Case, Graph, User
from rastro_api.db.report_models import ReportJob
from rastro_sdk.formats import ExportGraph
from rastro_sdk.reports import ReportData

# los mismos textos que la interfaz (i18n `legal_basis.*`)
LEGAL_BASIS = {
    "es": {
        "consent": "Consentimiento",
        "legal_obligation": "Obligación legal",
        "public_interest": "Interés público",
        "legitimate_interest": "Interés legítimo",
        "internal_security": "Seguridad interna",
    },
    "en": {
        "consent": "Consent",
        "legal_obligation": "Legal obligation",
        "public_interest": "Public interest",
        "legitimate_interest": "Legitimate interest",
        "internal_security": "Internal security",
    },
}


class TooManyEntities(Exception):
    """El grafo o la selección pasan del tope del informe: se sabe sin cargar nada."""


_ROW_OVERHEAD = 400  # claves y comillas de cada fila en el JSON (igual que la exportación)


def _size(*cols: Any) -> Any:
    """Suma, por fila, la sobrecarga fija y los bytes de cada columna (las nulas, a cero)."""
    parts = [func.coalesce(func.octet_length(cast(c, Text)), 0) for c in cols]
    return func.coalesce(func.sum(_ROW_OVERHEAD + sum(parts[1:], parts[0])), 0)


async def estimate_report_bytes(
    db: AsyncSession, graph_id: uuid.UUID, entity_ids: list[uuid.UUID] | None
) -> int:
    """Tamaño aproximado de lo que cargaría el informe, sin traer ninguna fila (F7).

    Cuenta las entidades pedidas (todas o la selección), los enlaces entre ellas y la procedencia
    de unas y otros, con la misma regla que `_export_graph`.
    """
    ents = select(Entity.id).where(Entity.graph_id == graph_id)
    if entity_ids is not None:
        ents = ents.where(Entity.id.in_(entity_ids))
    links = (Link.graph_id == graph_id, Link.source_id.in_(ents), Link.target_id.in_(ents))
    link_ids = select(Link.id).where(*links)
    total = 0
    for q in (
        select(
            _size(Entity.value, Entity.note, Entity.properties, Entity.display_overrides,
                  Entity.overlays, Entity.provenance)
        ).where(Entity.id.in_(ents)),
        select(_size(Link.label, Link.properties, Link.provenance)).where(*links),
        select(_size(Provenance.parameters, Provenance.source_name, Provenance.source_url)).where(
            Provenance.graph_id == graph_id,
            or_(Provenance.subject_id.in_(ents), Provenance.subject_id.in_(link_ids)),
        ),
    ):  # fmt: skip
        total += int(await db.scalar(q) or 0)
    return total


def _entity(e: Entity) -> dict[str, Any]:
    return {
        "id": str(e.id),
        "type_id": e.type_id,
        "value": e.value,
        "value_norm": e.value_norm,
        "properties": e.properties,
        "display_overrides": e.display_overrides,
        "weight": e.weight,
        "bookmark": e.bookmark,
        "note": e.note,
        "overlays": e.overlays,
        "pinned": e.pinned,
        "x": e.x,
        "y": e.y,
        "created_by": e.created_by,
        "created_at": ts(e.created_at),
        "updated_at": ts(e.updated_at),
        "provenance": e.provenance,
    }


def _link(ln: Link) -> dict[str, Any]:
    return {
        "id": str(ln.id),
        "source_id": str(ln.source_id),
        "target_id": str(ln.target_id),
        "label": ln.label,
        "properties": ln.properties,
        "direction": ln.direction,
        "style": ln.style,
        "thickness": ln.thickness,
        "color": ln.color,
        "count": ln.count,
        "manual": ln.manual,
        "provenance": ln.provenance,
    }


async def _export_graph(
    db: AsyncSession, job: ReportJob, graph: Graph, case: Case, catalog: CatalogService
) -> ExportGraph:
    """Solo las entidades pedidas, sus enlaces y su procedencia, con el tope mirado antes."""
    limit = jobs.MAX_REPORT_ENTITIES
    q = select(Entity).where(Entity.graph_id == graph.id)
    if job.scope == "selection":
        keep = [uuid.UUID(i) for i in dict.fromkeys(job.entity_ids or [])]
        if len(keep) > limit:
            raise TooManyEntities
        q = q.where(Entity.id.in_(keep))
    # una fila más que el tope basta para saber que se pasa, sin traer el resto
    rows = list((await db.scalars(q.order_by(Entity.created_at, Entity.id).limit(limit + 1))).all())
    if len(rows) > limit:
        raise TooManyEntities
    ids = [e.id for e in rows]
    link_rows = (
        await db.scalars(
            select(Link)
            .where(Link.graph_id == graph.id, Link.source_id.in_(ids), Link.target_id.in_(ids))
            .order_by(Link.id)
        )
    ).all()
    link_ids = select(Link.id).where(
        Link.graph_id == graph.id, Link.source_id.in_(ids), Link.target_id.in_(ids)
    )
    prov_rows = await db.scalars(
        select(Provenance).where(
            Provenance.graph_id == graph.id,
            or_(Provenance.subject_id.in_(ids), Provenance.subject_id.in_(link_ids)),
        )
    )
    entities = [_entity(e) for e in rows]
    used = sorted({e["type_id"] for e in entities})
    return ExportGraph(
        name=graph.name,
        case_name=case.name,
        entities=entities,
        links=[_link(ln) for ln in link_rows],
        provenance={str(p.id): provenance_record(p) for p in prov_rows},
        types={t: d for t in used if (d := catalog.get(t)) is not None},
        icons={
            f"{t}.svg": svg
            for t in used
            if not t.startswith("rastro.") and (svg := catalog.icon_svg(t)) is not None
        },
        evidences=None,
        meta={
            "rastro_version": RASTRO_VERSION,
            "exported_at": ts(datetime.now(UTC)),
            "exported_by": job.username,
            "graph_version": graph.version,
        },
    )


def attributions_of(provenance: Mapping[str, Mapping[str, Any]]) -> list[dict[str, str]]:
    """Una fila por fuente distinta de la procedencia del informe, con su atribución (F6b-1 D5;
    vacía si la fuente no la declara). En orden alfabético."""
    found: dict[str, str] = {}
    for rec in provenance.values():
        source = str(rec.get("source_name") or "")
        if not source:
            continue
        text = rec.get("attribution") or ""
        if text or source not in found:
            found[source] = found.get(source) or str(text)
    return [{"source": k, "text": v} for k, v in sorted(found.items())]


async def report_data(
    db: AsyncSession, job: ReportJob, graph: Graph, case: Case, catalog: CatalogService
) -> ReportData:
    eg = await _export_graph(db, job, graph, case, catalog)
    owner = await db.get(User, case.created_by)
    return ReportData(
        case={
            "name": case.name,
            "purpose": case.purpose,
            "legal_basis": LEGAL_BASIS[job.lang].get(case.legal_basis, case.legal_basis),
            "review_at": case.review_date.isoformat() if case.review_date else "",
            "owner": owner.username if owner else "",
        },
        graph=eg,
        author=job.username,
        generated_at=ts(datetime.now(UTC)),
        image_png=job.image,
        classification=job.classification,
        lang=job.lang,
        scope=job.scope,
        attributions=attributions_of(eg.provenance),
    )
