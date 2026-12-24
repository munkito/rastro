"""Reúne lo que necesita un exportador (`ExportGraph`) desde la BD (F4a-PLAN §1.3)."""

import asyncio
import json
import uuid
import zlib
from datetime import UTC, datetime
from typing import Any

from fastapi import HTTPException
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.catalog.service import CatalogService
from rastro_api.core.graph.model import ts
from rastro_api.core.graph.read import StateTooLarge, state_json
from rastro_api.db.graph_models import Provenance
from rastro_api.db.models import Case, Graph
from rastro_api.db.transform_models import Evidence
from rastro_sdk.formats import ExportGraph

RASTRO_VERSION = "0.1.0"
# El API tiene 512 MiB: el .rastro duplica las evidencias (copia gzip, ZIP y cuerpo de respuesta),
# unas 3 veces. Esos topes y el del estado salen del presupuesto común (`core/membudget.py`, F12).
MAX_EVIDENCE_BYTES = 24 * 1024 * 1024  # en total, ya descomprimidas
MAX_EVIDENCE_COMPRESSED = 16 * 1024 * 1024  # en total, tal como están en la BD


# Tope de la exportación síncrona, más bajo que el del estado (128 MiB): el JSON se parsea y se
# vuelve a serializar, y llega a ocupar ~5 veces su tamaño en una API de 512 MiB. Se mide sobre el
# JSON real, ya escapado (F5): una nota de caracteres de control pesa 6 bytes por carácter.
EXPORT_MAX_STATE_BYTES = 24 * 1024 * 1024
_ROW_OVERHEAD = 400  # claves y comillas de cada fila en el JSON
_ESTIMATE = text(
    """
SELECT
 (SELECT coalesce(sum(CAST(:o AS bigint) + octet_length(value) + octet_length(note)
   + octet_length(properties::text)
   + octet_length(display_overrides::text) + octet_length(overlays::text)
   + octet_length(provenance::text)), 0) FROM entities WHERE graph_id = :gid)
 + (SELECT coalesce(sum(CAST(:o AS bigint) + octet_length(label) + octet_length(properties::text)
   + octet_length(provenance::text)), 0) FROM links WHERE graph_id = :gid)
 + (SELECT coalesce(sum(CAST(:o AS bigint) + octet_length(parameters::text)
   + octet_length(source_name)
   + coalesce(octet_length(source_url), 0)), 0) FROM provenance WHERE graph_id = :gid)
"""
)


async def estimate_state_bytes(db: AsyncSession, graph_id: uuid.UUID) -> int:
    """Tamaño aproximado del JSON del grafo, sin traer ni construir nada."""
    return int(await db.scalar(_ESTIMATE, {"gid": graph_id, "o": _ROW_OVERHEAD}) or 0)


def record_of(p: Provenance) -> dict[str, Any]:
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
        "attribution": p.attribution,
    }


class EvidencesTooLarge(Exception):
    """Las evidencias del grafo no caben en el tope de una exportación."""


def _gunzip(body: bytes, budget: int) -> bytes:
    d = zlib.decompressobj(16 + zlib.MAX_WBITS)
    try:
        out = d.decompress(body, budget + 1)
    except zlib.error:
        raise ValueError("evidencia dañada") from None
    if len(out) > budget:
        raise EvidencesTooLarge
    return out


async def _evidences(db: AsyncSession, graph_id: uuid.UUID) -> dict[str, bytes]:
    """Una evidencia por hash, leídas de una en una y con tope antes de traer ningún cuerpo."""
    sizes = (
        await db.execute(
            select(Evidence.sha256, func.max(func.octet_length(Evidence.body_gz)))
            .where(Evidence.graph_id == graph_id)
            .group_by(Evidence.sha256)
        )
    ).all()
    if sum(n for _, n in sizes) > MAX_EVIDENCE_COMPRESSED:
        raise EvidencesTooLarge
    out: dict[str, bytes] = {}
    budget = MAX_EVIDENCE_BYTES
    for sha, _n in sizes:
        body = await db.scalar(
            select(Evidence.body_gz)
            .where(Evidence.graph_id == graph_id, Evidence.sha256 == sha)
            .limit(1)
        )
        assert body is not None
        data = await asyncio.to_thread(_gunzip, body, budget)
        out[sha] = data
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
    if await estimate_state_bytes(db, graph.id) > EXPORT_MAX_STATE_BYTES:
        raise HTTPException(413, "export_too_large")
    try:  # la estimación se queda corta con el escapado: la BD mide el JSON construido (F5)
        raw = await state_json(db, graph.id, "objects", max_bytes=EXPORT_MAX_STATE_BYTES)
    except StateTooLarge:
        raise HTTPException(413, "export_too_large") from None
    assert raw is not None
    state = json.loads(raw)
    del raw  # el texto ya no hace falta: no se tiene a la vez que sus objetos
    entities: list[dict[str, Any]] = state["entities"] or []
    links: list[dict[str, Any]] = state["links"] or []
    prov_rows = await db.scalars(select(Provenance).where(Provenance.graph_id == graph.id))
    provenance = {str(p.id): record_of(p) for p in prov_rows}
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
