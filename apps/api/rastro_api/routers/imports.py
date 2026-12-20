"""Importar y exportar (F4a, docs/api/F4a.md): subir, vista previa, empezar, estado y descarga."""

import hashlib
import re
import unicodedata
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import undefer

from rastro_api.core.audit.log import record
from rastro_api.core.auth.deps import DB, CurrentUser
from rastro_api.core.cases.access import ensure_can_write, load_case, load_graph, parse_id
from rastro_api.core.catalog import CatalogDep
from rastro_api.core.formats.registry import FormatRegistry
from rastro_api.core.imports import jobs, limits
from rastro_api.core.imports.export import EvidencesTooLarge, gather
from rastro_api.core.imports.export_run import ExportRejected, run_export
from rastro_api.core.transforms.runs import legal_basis_ok
from rastro_api.db.import_models import ImportJob
from rastro_api.db.models import Graph
from rastro_api.settings import get_settings
from rastro_sdk.formats import ExportGraph

router = APIRouter(tags=["imports"])
EXPORT_ROLES = {"admin", "analyst"}
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_UNSAFE_NAME = re.compile(r"[^A-Za-z0-9._ -]+")


class StartIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mapping: dict[str, Any]


def formats(request: Request) -> FormatRegistry:
    return request.app.state.formats  # type: ignore[no-any-return]


def _rejected(exc: jobs.ImportRejected) -> JSONResponse:
    return JSONResponse({"detail": exc.code, "info": exc.detail}, status_code=exc.status)


async def read_capped(request: Request, limit: int, code: str = "file_too_large") -> bytes:
    """El cuerpo entero, cortando en cuanto pasa del tope (no se fía de Content-Length)."""
    chunks, size = [], 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > limit:
            raise HTTPException(413, code)
        chunks.append(chunk)
    return b"".join(chunks)


async def _legal_basis(db: DB, user: CurrentUser, case_id: Any) -> None:
    """Importar es tratar datos: como un transform, pide caso abierto y revisión sin vencer."""
    case, _ = await load_case(db, user, str(case_id))
    if not legal_basis_ok(case):
        raise HTTPException(403, "legal_basis_required")


def _declared_size(request: Request, limit: int) -> int:
    """Lo que se reserva del presupuesto: Content-Length si es creíble; si no, el tope entero."""
    raw = request.headers.get("content-length", "")
    return min(int(raw), limit) if raw.isdigit() else limit


def _options(sheet: str | None) -> dict[str, Any]:
    return {"sheet": sheet[:100]} if sheet else {}


@router.post("/api/graphs/{graph_id}/imports", status_code=201)
async def upload(
    graph_id: str,
    request: Request,
    user: CurrentUser,
    db: DB,
    filename: Annotated[str, Query(min_length=1, max_length=255)],
    format: Annotated[str | None, Query(max_length=64)] = None,
    sheet: Annotated[str | None, Query(max_length=100)] = None,
) -> Any:
    if _CONTROL.search(filename) or (format and _CONTROL.search(format)):
        raise HTTPException(422, "bad_filename")
    if sheet and _CONTROL.search(sheet):
        raise HTTPException(422, "bad_sheet")
    graph, role = await load_graph(db, user, graph_id)
    ensure_can_write(user, role)
    await _legal_basis(db, user, graph.case_id)
    limit = get_settings().import_max_bytes
    me, reserved = str(user.id), _declared_size(request, limit)
    try:  # tope por usuario y de bytes en vuelo, antes de guardar el cuerpo en memoria (F16)
        limits.gate.start_upload(me, reserved, limit * limits.UPLOAD_BUDGET_FACTOR)
    except jobs.ImportRejected as exc:
        return _rejected(exc)
    try:
        data = await read_capped(request, limit)
        job, preview = await jobs.create(
            db,
            formats=formats(request),
            user=user,
            graph=graph,
            filename=filename,
            data=data,
            format_id=format,
            options=_options(sheet),
        )
        await db.commit()
    except jobs.ImportRejected as exc:
        await db.rollback()
        return _rejected(exc)
    finally:
        limits.gate.end_upload(me, reserved)
    if job.status == "queued":
        await _enqueue(request, job)
    return {"import": jobs.job_out(job), "preview": preview}


async def _enqueue(request: Request, job: ImportJob) -> None:
    await request.app.state.arq.enqueue_job(jobs.JOB_FUNCTION, str(job.id), _job_id=f"imp:{job.id}")


async def _load_job(
    db: DB, user: CurrentUser, import_id: str, *, write: bool, with_data: bool = False
) -> ImportJob:
    job = await db.get(
        ImportJob,
        parse_id(import_id),
        with_for_update=write,
        options=[undefer(ImportJob.data)] if with_data else [],
    )
    if job is None:
        raise HTTPException(404, "not_found")
    _, role = await load_graph(db, user, str(job.graph_id))  # 404 si no puede ver el caso
    if write:
        ensure_can_write(user, role)
        if job.user_id != user.id and user.role != "admin":
            raise HTTPException(403, "forbidden")
    return job


@router.get("/api/imports/{import_id}")
async def status(import_id: str, request: Request, user: CurrentUser, db: DB) -> dict[str, Any]:
    job = await _load_job(db, user, import_id, write=False)
    live = (
        await request.app.state.redis.get(jobs.progress_key(job.id))
        if job.status == "running"
        else None
    )
    return jobs.job_out(job, int(live) if live else None)


@router.post("/api/imports/{import_id}/preview")
async def repreview(
    import_id: str,
    request: Request,
    user: CurrentUser,
    db: DB,
    sheet: Annotated[str | None, Query(max_length=100)] = None,
) -> Any:
    """Otra hoja del mismo XLSX, sin volver a subirlo."""
    job = await _load_job(db, user, import_id, write=True, with_data=True)
    spec = formats(request).importers.get(job.format_id)
    if job.status != "awaiting_mapping" or spec is None or job.data is None:
        return JSONResponse({"detail": "not_awaiting_mapping"}, status_code=409)
    try:
        preview = await jobs.preview(spec, job.data, job.filename, _options(sheet), str(user.id))
    except jobs.ImportRejected as exc:
        return _rejected(exc)
    job.options = _options(sheet)
    await db.commit()
    return {"import": jobs.job_out(job), "preview": preview}


@router.post("/api/imports/{import_id}/start", status_code=202)
async def start(import_id: str, body: StartIn, request: Request, user: CurrentUser, db: DB) -> Any:
    job = await _load_job(db, user, import_id, write=True)
    graph = await db.get(Graph, job.graph_id)
    await _legal_basis(db, user, graph.case_id if graph else None)
    try:
        await jobs.start(db, job, body.mapping)
    except jobs.ImportRejected as exc:
        return _rejected(exc)
    await db.commit()
    await _enqueue(request, job)
    return jobs.job_out(job)


@router.post("/api/imports/{import_id}/cancel", status_code=202)
async def cancel(import_id: str, request: Request, user: CurrentUser, db: DB) -> Any:
    job = await _load_job(db, user, import_id, write=True)
    running = await jobs.cancel(db, job)
    await db.commit()
    if running:
        await request.app.state.redis.set(jobs.cancel_key(job.id), "1", ex=3600)
    return jobs.job_out(job)


def _download_name(graph_name: str, ext: str) -> str:
    ascii_name = unicodedata.normalize("NFKD", graph_name).encode("ascii", "ignore").decode()
    base = _UNSAFE_NAME.sub("", ascii_name).strip(" .") or "grafo"
    return f"{base[:80]}{ext}"


@router.get("/api/graphs/{graph_id}/export")
async def export(
    graph_id: str,
    request: Request,
    user: CurrentUser,
    db: DB,
    catalog: CatalogDep,
    format: Annotated[str, Query(max_length=64)],
    evidences: bool = False,
) -> Response:
    graph, _case_role = await load_graph(db, user, graph_id)
    # datos completos: manda el rol global (analista o admin), aunque en el caso sea lector
    # (decisión del usuario, 19/12/2026); con acceso al caso, que ya comprueba load_graph
    if user.role not in EXPORT_ROLES:
        raise HTTPException(403, "forbidden")
    spec = formats(request).exporters.get(format)
    if spec is None:
        raise HTTPException(404, "unknown_format")
    case, _ = await load_case(db, user, str(graph.case_id))
    with_ev = evidences and spec.id == "core.rastro"

    async def _gather() -> ExportGraph:
        return await gather(
            db, graph, case, catalog, with_evidences=with_ev, exported_by=user.username
        )

    try:
        eg, body = await run_export(_gather, spec, user.id)
    except EvidencesTooLarge:
        raise HTTPException(413, "evidences_too_large") from None
    except ExportRejected as exc:
        raise HTTPException(exc.status, exc.code) from None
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
    name = _download_name(graph.name, spec.extension)
    return Response(
        body,
        media_type=spec.media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{name}"',
            "X-Content-Type-Options": "nosniff",
            "X-Rastro-SHA256": sha,
        },
    )
