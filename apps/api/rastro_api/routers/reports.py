"""Informes PDF/DOCX e imagen del grafo (F4b, docs/api/F4b.md)."""

import asyncio
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, ValidationError
from sqlalchemy.orm import undefer

from rastro_api.core.audit.log import record
from rastro_api.core.auth.deps import DB, CurrentUser
from rastro_api.core.cases.access import load_case, load_graph, parse_id
from rastro_api.core.reports import jobs
from rastro_api.core.reports.image import REPORT_MAX_BODY_BYTES, BadImage, decode_png_async
from rastro_api.core.reports.registry import ReportRegistry
from rastro_api.core.slots import UserSlots
from rastro_api.core.transforms.runs import legal_basis_ok
from rastro_api.db.models import Graph
from rastro_api.db.report_models import ReportJob
from rastro_api.routers.imports import EXPORT_ROLES, _download_name, read_capped

router = APIRouter(tags=["reports"])
# Un informe guarda en memoria hasta 3 copias de un cuerpo de 28 MiB: dos huecos para todo el
# proceso y uno por usuario; sin hueco tras REPORT_WAIT s, 429 `report_busy` (F15). El cuerpo se
# lee con un plazo (REPORT_BODY_TIMEOUT) para que un envío lento no retenga el hueco.
# Decidido por Claude; revisable.
REPORT_SLOTS = UserSlots(2, 1)
REPORT_WAIT = 3.0
REPORT_BODY_TIMEOUT = 60.0


class ReportIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    format: Annotated[str, Field(max_length=64)]
    scope: Literal["graph", "selection"] = "graph"
    # el tope de 2.000 lo pone `jobs.create` (422 `too_many_entities`); este solo acota la lista
    entity_ids: Annotated[list[str], Field(max_length=200_000)] | None = None
    lang: Literal["es", "en"] = "es"
    classification: Literal["none", "internal", "confidential"] = "confidential"
    image_png: Annotated[str, Field(max_length=28 * 1024 * 1024)] | None = None


class ImageExportIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    format: Literal["png", "svg"]
    scope: Literal["graph", "view"]
    entities: Annotated[StrictInt, Field(ge=0, le=1_000_000)]
    legend: StrictBool = False


def registry(request: Request) -> ReportRegistry:
    return request.app.state.reports  # type: ignore[no-any-return]


def _rejected(exc: jobs.ReportRejected) -> JSONResponse:
    return JSONResponse({"detail": exc.code, "info": exc.info}, status_code=exc.status)


async def _report_body(request: Request) -> ReportIn:
    """El cuerpo, contado al leer (un envío por trozos no trae Content-Length) y validado."""
    raw = await read_capped(request, REPORT_MAX_BODY_BYTES, "body_too_large")
    try:
        return ReportIn.model_validate_json(raw)
    except ValidationError as exc:
        raise RequestValidationError(exc.errors(include_url=False, include_input=False)) from None


@router.post("/api/graphs/{graph_id}/reports", status_code=202)
async def create(graph_id: str, request: Request, user: CurrentUser, db: DB) -> Any:
    graph, _ = await load_graph(db, user, graph_id)  # 404 sin acceso al caso
    # datos completos: manda el rol global, como al exportar (F4a-01, decisión del usuario);
    # antes de leer el cuerpo, para que quien no puede pedir informes no gaste memoria (F15)
    if user.role not in EXPORT_ROLES:
        raise HTTPException(403, "forbidden")
    slots, uid = REPORT_SLOTS, user.id  # el id, antes: tras `commit` el usuario se recarga
    if not await slots.acquire(uid, REPORT_WAIT):
        return JSONResponse({"detail": "report_busy", "info": None}, status_code=429)
    try:
        return await _create(graph, request, user, db)
    finally:
        slots.release(uid)


async def _create(graph: Graph, request: Request, user: CurrentUser, db: DB) -> Any:
    try:
        async with asyncio.timeout(REPORT_BODY_TIMEOUT):
            body = await _report_body(request)
    except TimeoutError:
        raise HTTPException(408, "body_timeout") from None
    spec = registry(request).writers.get(body.format)
    if spec is None:
        raise HTTPException(404, "unknown_format")
    case, _ = await load_case(db, user, str(graph.case_id))
    if not legal_basis_ok(case):
        raise HTTPException(403, "legal_basis_required")
    if body.image_png:  # antes de descodificar: con un informe en marcha no se gasta CPU
        try:
            await jobs.ensure_idle(db, user)
        except jobs.ReportRejected as exc:
            await db.rollback()
            return _rejected(exc)
    try:
        image = await decode_png_async(body.image_png) if body.image_png else None
    except BadImage:
        return JSONResponse({"detail": "bad_image", "info": None}, status_code=422)
    try:
        job = await jobs.create(
            db,
            user=user,
            graph=graph,
            format_id=spec.id,
            scope=body.scope,
            entity_ids=body.entity_ids if body.scope == "selection" else None,
            lang=body.lang,
            classification=body.classification,
            image=image,
        )
    except jobs.ReportRejected as exc:
        await db.rollback()
        return _rejected(exc)
    await db.commit()
    await request.app.state.arq.enqueue_job(jobs.JOB_FUNCTION, str(job.id), _job_id=f"rep:{job.id}")
    return jobs.job_out(job)


async def _own_job(
    db: DB, user: CurrentUser, report_id: str, *, with_file: bool = False
) -> ReportJob:
    """Solo quien lo pidió (o un admin) lo ve, y solo si sigue teniendo acceso al caso."""
    job = await db.get(
        ReportJob,
        parse_id(report_id),
        with_for_update=True,
        options=[undefer(ReportJob.file)] if with_file else [],
    )
    if job is None or (job.user_id != user.id and user.role != "admin"):
        raise HTTPException(404, "not_found")
    await load_graph(db, user, str(job.graph_id))
    return job


@router.get("/api/reports/{report_id}")
async def status(report_id: str, user: CurrentUser, db: DB) -> dict[str, Any]:
    return jobs.job_out(await _own_job(db, user, report_id))


@router.get("/api/reports/{report_id}/file")
async def download(report_id: str, request: Request, user: CurrentUser, db: DB) -> Response:
    job = await _own_job(db, user, report_id, with_file=True)
    if job.status != "done":
        raise HTTPException(409, "not_ready")
    if job.file is None:
        raise HTTPException(410, "gone")
    spec = registry(request).writers.get(job.format_id)
    graph = await db.get(Graph, job.graph_id)
    assert graph is not None
    body = job.file
    job.file, job.downloaded_at = None, datetime.now(UTC)
    record(
        db,
        actor=user.username,
        action="graph.report",
        case_id=graph.case_id,
        target=str(graph.id),
        details={
            "graph_id": str(graph.id),
            "report_id": str(job.id),
            "format": job.format_id,
            "scope": job.scope,
            "entities": job.entities,
            "classification": job.classification,
            "lang": job.lang,
            "sha256": job.sha256,
            "bytes": len(body),
        },
    )
    await db.commit()
    ext = spec.extension if spec else ".bin"
    media = spec.media_type if spec else "application/octet-stream"
    return Response(
        body,
        media_type=media,
        headers={
            "Content-Disposition": f'attachment; filename="{_download_name(graph.name, ext)}"',
            "X-Content-Type-Options": "nosniff",
            "X-Rastro-SHA256": job.sha256 or "",
            "Cache-Control": "no-store",
        },
    )


@router.post("/api/graphs/{graph_id}/image-exports", status_code=201)
async def image_export(graph_id: str, body: ImageExportIn, user: CurrentUser, db: DB) -> Any:
    """La imagen la dibuja el navegador; aquí solo queda en la auditoría. Sin esto, no se baja."""
    graph, _ = await load_graph(db, user, graph_id)  # cualquiera que vea el grafo
    record(
        db,
        actor=user.username,
        action="graph.export_image",
        case_id=graph.case_id,
        target=str(graph.id),
        details={"graph_id": str(graph.id), **body.model_dump()},
    )
    await db.commit()
    return {"ok": True}
