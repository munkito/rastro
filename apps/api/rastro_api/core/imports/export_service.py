"""Exportación de un grafo: permisos, formato, ejecución con hueco y auditoría (F7 · E2).

Es lo que hacía el router `GET /api/graphs/{id}/export`, para que el MCP exporte con las mismas
reglas. Quien llama traduce `ExportFailed` a su protocolo (HTTP o error de herramienta).
"""

import hashlib
import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass

from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.audit.log import record
from rastro_api.core.cases.access import load_case, load_graph
from rastro_api.core.catalog import CatalogService
from rastro_api.core.imports.export import EvidencesTooLarge, gather
from rastro_api.core.imports.export_run import ExportRejected, run_export
from rastro_api.db.models import Graph, User
from rastro_sdk.formats import ExporterSpec, ExportGraph

EXPORT_ROLES = {"admin", "analyst"}
_UNSAFE_NAME = re.compile(r"[^A-Za-z0-9._ -]+")


class ExportFailed(Exception):
    """La exportación no se hizo; `status` es el HTTP equivalente y `code` el código estable."""

    def __init__(self, status: int, code: str) -> None:
        super().__init__(code)
        self.status, self.code = status, code


@dataclass(frozen=True)
class ExportResult:
    body: bytes
    spec: ExporterSpec
    sha256: str
    filename: str
    graph: Graph
    entities: int
    links: int


def download_name(graph_name: str, ext: str) -> str:
    ascii_name = unicodedata.normalize("NFKD", graph_name).encode("ascii", "ignore").decode()
    base = _UNSAFE_NAME.sub("", ascii_name).strip(" .") or "grafo"
    return f"{base[:80]}{ext}"


async def export_graph(
    db: AsyncSession,
    user: User,
    catalog: CatalogService,
    exporters: Mapping[str, ExporterSpec],
    graph_id: str,
    format: str,
    *,
    evidences: bool = False,
) -> ExportResult:
    """Exporta el grafo y deja `graph.export` en la auditoría (y confirma).

    `load_graph` da 404 si el usuario no ve el caso; después manda el rol global (analista o
    admin), aunque en el caso sea lector (decisión del usuario, 19/12/2026)."""
    try:
        graph, _case_role = await load_graph(db, user, graph_id)
    except HTTPException as exc:  # 404: no existe o no lo ve
        raise ExportFailed(exc.status_code, str(exc.detail)) from None
    if user.role not in EXPORT_ROLES:
        raise ExportFailed(403, "forbidden")
    spec = exporters.get(format)
    if spec is None:
        raise ExportFailed(404, "unknown_format")
    case, _ = await load_case(db, user, str(graph.case_id))  # ya visible: no falla
    with_ev = evidences and spec.id == "core.rastro"

    async def _gather() -> ExportGraph:
        return await gather(
            db, graph, case, catalog, with_evidences=with_ev, exported_by=user.username
        )

    try:
        eg, body = await run_export(_gather, spec, user.id, with_evidences=with_ev)
    except EvidencesTooLarge:
        raise ExportFailed(413, "evidences_too_large") from None
    except ExportRejected as exc:
        raise ExportFailed(exc.status, exc.code) from None
    sha = hashlib.sha256(body).hexdigest()
    record(
        db,
        actor=user.username,
        action="graph.export",
        case_id=graph.case_id,
        target=str(graph.id),
        details={
            "graph_id": str(graph.id),
            "format": spec.id,
            "entities": len(eg.entities),
            "links": len(eg.links),
            "evidences": len(eg.evidences or {}),
            "sha256": sha,
            "bytes": len(body),
        },
    )
    await db.commit()
    return ExportResult(
        body=body,
        spec=spec,
        sha256=sha,
        filename=download_name(graph.name, spec.extension),
        graph=graph,
        entities=len(eg.entities),
        links=len(eg.links),
    )
