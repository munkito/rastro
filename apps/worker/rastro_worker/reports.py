"""Genera un informe en el worker (F4b-PLAN §1.2): reúne los datos, llama al plugin y guarda.

Vuelve a comprobar la base jurídica y el tope al ejecutar: entre el pedido y la cola el caso
puede haberse cerrado o el grafo, crecido.
"""

import asyncio
import hashlib
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import undefer

from rastro_api.core.packages.runtime import refresh_ctx
from rastro_api.core.reports import jobs
from rastro_api.core.reports.gather import TooManyEntities, estimate_report_bytes, report_data
from rastro_api.core.transforms.runs import legal_basis_ok
from rastro_api.db.base import get_engine
from rastro_api.db.models import Case, Graph
from rastro_api.db.report_models import ReportJob
from rastro_api.logging_setup import log
from rastro_worker.report_render import render_report

WRITE_TIMEOUT = 300.0
INTERRUPTED = "El trabajo se interrumpió (tiempo máximo o reinicio del worker)"


async def _finish(
    job_id: uuid.UUID, status: str, *, error: str | None = None, **fields: Any
) -> None:
    async with AsyncSession(get_engine(), expire_on_commit=False) as db:
        job = await db.get(ReportJob, job_id, with_for_update=True)
        if job is None:
            return
        job.status, job.error, job.image = status, (error or None), None
        job.finished_at = datetime.now(UTC)
        job.progress = 100 if status == "done" else job.progress
        for k, v in fields.items():
            setattr(job, k, v)
        await db.commit()


async def _abort_running(job_id: uuid.UUID) -> None:
    async with AsyncSession(get_engine()) as db:
        job = await db.get(ReportJob, job_id)
        running = job is not None and job.status == "running"
    if running:
        await _finish(job_id, "error", error=INTERRUPTED)


async def run_report(ctx: dict[str, Any], report_id: str) -> str:
    """arq cancela con `CancelledError` (tiempo máximo o apagado): el informe pasa a error, no
    se queda «en curso» bloqueando al usuario hasta que caduque."""
    try:
        return await _run_report(ctx, report_id)
    except asyncio.CancelledError:
        await asyncio.shield(_abort_running(uuid.UUID(report_id)))
        raise


async def _run_report(ctx: dict[str, Any], report_id: str) -> str:
    job_id = uuid.UUID(report_id)
    await refresh_ctx(ctx)  # nombres e iconos de los tipos de paquetes instalados (F6 · E5)
    async with AsyncSession(get_engine(), expire_on_commit=False) as db:
        job = await db.get(
            ReportJob, job_id, with_for_update=True, options=[undefer(ReportJob.image)]
        )
        if job is None or job.status != "queued":
            return "skipped"
        job.status = "running"
        await db.commit()
        graph = await db.get(Graph, job.graph_id)
        case = await db.get(Case, graph.case_id) if graph else None
        if graph is None or case is None or not legal_basis_ok(case):
            await _finish(job_id, "error", error="El caso ya no tiene base jurídica válida")
            return "error"
        # F7: se mide antes de traer nada; un grafo ligero en entidades puede pesar cientos de MB
        keep = [uuid.UUID(i) for i in job.entity_ids or []] if job.scope == "selection" else None
        size = await estimate_report_bytes(db, graph.id, keep)
        if size > jobs.MAX_REPORT_BYTES:
            mib = jobs.MAX_REPORT_BYTES // (1024 * 1024)
            await _finish(
                job_id,
                "error",
                error=f"report_too_large: el grafo pesa demasiado para un informe (máximo "
                f"{mib} MiB); usa una selección o exporta en CSV",
            )
            return "error"
        try:
            data = await report_data(db, job, graph, case, ctx["catalog"])
        except TooManyEntities:
            await _finish(
                job_id, "error", error="El grafo ha crecido por encima del tope del informe"
            )
            return "error"
        except Exception:
            log.exception("report.gather_failed", report_id=report_id)
            await _finish(job_id, "error", error="No se pudieron reunir los datos del informe")
            return "error"
    if len(data.graph.entities) > jobs.MAX_REPORT_ENTITIES:
        await _finish(job_id, "error", error="El grafo ha crecido por encima del tope del informe")
        return "error"
    entities = len(data.graph.entities)
    spec = ctx["reports"].writers.get(job.format_id)
    if spec is None:
        await _finish(job_id, "error", error="El formato del informe ya no está instalado")
        return "error"
    try:
        box = [data]  # el render lo serializa y suelta: en el worker no quedan dos copias
        del data
        body = await render_report(spec.id, box, WRITE_TIMEOUT)
    except TimeoutError:
        await _finish(job_id, "error", error="El informe tarda demasiado en generarse")
        return "error"
    except Exception as exc:  # un plugin que falla no tumba el worker
        log.exception("report.write_failed", report_id=report_id)
        await _finish(
            job_id, "error", error=f"No se pudo generar el informe ({type(exc).__name__})"
        )
        return "error"
    await _finish(
        job_id,
        "done",
        file=body,
        size=len(body),
        sha256=hashlib.sha256(body).hexdigest(),
        entities=entities,
    )
    return "done"
