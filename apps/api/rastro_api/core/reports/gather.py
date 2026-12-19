"""Reúne lo que necesita un generador de informe (`ReportData`) desde la BD (F4b-PLAN §1.2)."""

from dataclasses import replace
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.catalog.service import CatalogService
from rastro_api.core.graph.model import ts
from rastro_api.core.imports.export import gather as gather_graph
from rastro_api.db.models import Case, Graph, User
from rastro_api.db.report_models import ReportJob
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


async def report_data(
    db: AsyncSession, job: ReportJob, graph: Graph, case: Case, catalog: CatalogService
) -> ReportData:
    eg = await gather_graph(
        db, graph, case, catalog, with_evidences=False, exported_by=job.username
    )
    if job.scope == "selection":
        keep = set(job.entity_ids or [])
        ents = [e for e in eg.entities if str(e["id"]) in keep]
        links = [
            ln for ln in eg.links if str(ln["source_id"]) in keep and str(ln["target_id"]) in keep
        ]
        used = {e["type_id"] for e in ents}
        eg = replace(
            eg,
            entities=ents,
            links=links,
            types={t: d for t, d in eg.types.items() if t in used},
        )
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
    )
