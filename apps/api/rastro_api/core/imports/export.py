"""Reúne lo que necesita un exportador (`ExportGraph`) desde la BD (F4a-PLAN §1.3)."""

import json
import uuid
import zlib
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.catalog.service import CatalogService
from rastro_api.core.graph.model import ts
from rastro_api.core.graph.read import state_json
from rastro_api.db.graph_models import Provenance
from rastro_api.db.models import Case, Graph
from rastro_api.db.transform_models import Evidence
from rastro_sdk.formats import ExportGraph

RASTRO_VERSION = "0.1.0"
MAX_EVIDENCE_BYTES = 200 * 1024 * 1024  # en total, ya descomprimidas


def _record(p: Provenance) -> dict[str, Any]:
    return {
        "id": str(p.id),
        "transform_id": p.transform_id,
        "transform_version": p.transform_version,
        "run_id": str(p.run_id) if p.run_id else None,
        "input_entity_id": str(p.input_entity_id) if p.input_entity_id else None,
        "parameters": p.parameters,
        "executed_by": p.executed_by,
        "executed_at": ts(p.executed_at),
        "source_name": p.source_name,
        "source_url": p.source_url,
        "raw_response_sha256": p.raw_response_sha256,
        "raw_response_ref": p.raw_response_ref,
    }


def _gunzip(body: bytes, budget: int) -> bytes:
    d = zlib.decompressobj(16 + zlib.MAX_WBITS)
    out = d.decompress(body, budget + 1)
    if len(out) > budget:
        raise ValueError("evidencias demasiado grandes")
    return out


async def _evidences(db: AsyncSession, graph_id: uuid.UUID) -> dict[str, bytes]:
    out: dict[str, bytes] = {}
    budget = MAX_EVIDENCE_BYTES
    rows = await db.execute(
        select(Evidence.sha256, Evidence.body_gz).where(Evidence.graph_id == graph_id)
    )
    for sha, body in rows:
        if sha in out:
            continue
        out[sha] = data = _gunzip(body, budget)
        budget -= len(data)
    return out


async def gather(
    db: AsyncSession,
    graph: Graph,
    case: Case,
    catalog: CatalogService,
    *,
    with_evidences: bool,
    exported_by: str,
) -> ExportGraph:
    raw = await state_json(db, graph.id, "objects")
    assert raw is not None
    state = json.loads(raw)
    entities: list[dict[str, Any]] = state["entities"] or []
    links: list[dict[str, Any]] = state["links"] or []
    prov_rows = await db.scalars(select(Provenance).where(Provenance.graph_id == graph.id))
    provenance = {str(p.id): _record(p) for p in prov_rows}
    used = sorted({e["type_id"] for e in entities})
    types = {t: d for t in used if (d := catalog.get(t)) is not None}
    icons = {
        f"{t}.svg": svg
        for t in used
        if not t.startswith("rastro.") and (svg := catalog.icon_svg(t)) is not None
    }
    return ExportGraph(
        name=graph.name,
        case_name=case.name,
        entities=entities,
        links=links,
        provenance=provenance,
        types=types,
        icons=icons,
        evidences=await _evidences(db, graph.id) if with_evidences else None,
        meta={
            "rastro_version": RASTRO_VERSION,
            "exported_at": ts(datetime.now(UTC)),
            "exported_by": exported_by,
            "graph_version": state["version"],
        },
    )
