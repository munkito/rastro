"""Importar y exportar (F4a, docs/api/F4a.md): subir, vista previa, empezar, estado y descarga."""

import asyncio
import re
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import undefer

from rastro_api.core.auth.deps import DB, CurrentUser
from rastro_api.core.cases.access import ensure_can_write, load_case, load_graph, parse_id
from rastro_api.core.catalog import CatalogDep
from rastro_api.core.formats.registry import FormatRegistry
from rastro_api.core.imports import jobs, limits
from rastro_api.core.imports.export_service import (
    EXPORT_ROLES,
    ExportFailed,
    download_name,
    export_graph,
)
from rastro_api.core.transforms.runs import legal_basis_ok
from rastro_api.db.import_models import ImportJob
from rastro_api.db.models import Graph
from rastro_api.settings import get_settings

router = APIRouter(tags=["imports"])
_download_name = download_name  # reports.py lo importa de aquí
__all__ = ["EXPORT_ROLES", "_download_name", "read_capped", "router"]
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


class StartIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mapping: dict[str, Any]


def formats(request: Request) -> FormatRegistry:
    return request.app.state.formats  # type: ignore[no-any-return]


def _rejected(exc: jobs.ImportRejected) -> JSONResponse:
    return JSONResponse({"detail": exc.code, "info": exc.detail}, status_code=exc.status)


async def read_capped(
    request: Request,
    limit: int,
    code: str = "file_too_large",
    *,
    deadline: float | None = None,
) -> bytes:
    """El cuerpo entero, cortando en cuanto pasa del tope (no se fía de Content-Length). Con
    `deadline`, 408 `upload_too_slow` si no llega entero en esos segundos (escaneo de F8, F7)."""
    chunks, size = [], 0
    try:
        async with asyncio.timeout(deadline):
            async for chunk in request.stream():
                size += len(chunk)
                if size > limit:
                    raise HTTPException(413, code)
                chunks.append(chunk)
    except TimeoutError:
        raise HTTPException(408, "upload_too_slow") from None
    return b"".join(chunks)


async def _legal_basis(db: DB, user: CurrentUser, case_id: Any) -> None:
    """Importar es tratar datos: como un transform, pide caso abierto y revisión sin vencer."""
    case, _ = await load_case(db, user, str(case_id))
    if case.purged_at is not None:  # purgado por retención (F8-03): solo lectura
        raise HTTPException(409, "case_purged")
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
    settings = get_settings()
    limit = settings.import_max_bytes
    me, reserved = str(user.id), _declared_size(request, limit)
    try:  # tope por usuario y de bytes en vuelo, antes de guardar el cuerpo en memoria (F16)
        limits.gate.start_upload(me, reserved, limit * limits.UPLOAD_BUDGET_FACTOR, user_cap=limit)
    except jobs.ImportRejected as exc:
        return _rejected(exc)
    try:
        # sin transacción abierta mientras llega el cuerpo: la conexión vuelve al pool (F7)
        await db.commit()
        data = await read_capped(request, limit, deadline=settings.import_upload_seconds)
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
    db: DB,
    user: CurrentUser,
    import_id: str,
    *,
    write: bool,
    with_data: bool = False,
    lock: bool = True,
) -> ImportJob:
    job = await db.get(
        ImportJob,
        parse_id(import_id),
        with_for_update=write and lock,
        populate_existing=True,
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
    """Otra hoja del mismo XLSX, sin volver a subirlo. La fila no se bloquea mientras se lee
    el fichero (escaneo de F8, F14): se lee sin bloqueo, se suelta la conexión durante la vista
    previa y solo al guardar se bloquea y se comprueba que sigue esperando mapeo."""
    job = await _load_job(db, user, import_id, write=True, with_data=True, lock=False)
    # releer el fichero es tratar datos: como al subir y al empezar (pasada dirigida de F8)
    graph = await db.get(Graph, job.graph_id)
    await _legal_basis(db, user, graph.case_id if graph else None)
    spec = formats(request).importers.get(job.format_id)
    if job.status != "awaiting_mapping" or spec is None or job.data is None:
        return JSONResponse({"detail": "not_awaiting_mapping"}, status_code=409)
    data, filename = job.data, job.filename
    await db.commit()  # la conexión vuelve al pool mientras dura la vista previa
    try:
        preview = await jobs.preview(
            spec, data, filename, _options(sheet), str(user.id), plugins_dir=formats(request).root
        )
    except jobs.ImportRejected as exc:
        return _rejected(exc)
    del data
    job = await _load_job(db, user, import_id, write=True)
    if job.status != "awaiting_mapping":
        await db.rollback()
        return JSONResponse({"detail": "not_awaiting_mapping"}, status_code=409)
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
    try:
        res = await export_graph(
            db, user, catalog, formats(request).exporters, graph_id, format, evidences=evidences
        )
    except ExportFailed as exc:
        raise HTTPException(exc.status, exc.code) from None
    return Response(
        res.body,
        media_type=res.spec.media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{res.filename}"',
            "X-Content-Type-Options": "nosniff",
            "X-Rastro-SHA256": res.sha256,
        },
    )
