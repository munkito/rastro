"""Ciclo de vida de una importación (F4a-PLAN §1.2): subir, vista previa, empezar, cancelar.

El análisis pesado y la escritura en el grafo los hace el worker (`run_import`). Aquí solo se
guarda el fichero, se prepara la vista previa del asistente y se encola.
"""

import asyncio
import hashlib
import json
import uuid
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.formats.registry import FormatRegistry
from rastro_api.core.imports import limits, parse_run
from rastro_api.core.imports.limits import ImportRejected as ImportRejected
from rastro_api.core.transforms.runs import legal_basis_ok
from rastro_api.db.import_models import ImportJob
from rastro_api.db.models import Case, Graph, User
from rastro_api.settings import get_settings
from rastro_sdk.formats import ImporterSpec, ImportSource
from rastro_sdk.read_errors import FormatError

ACTIVE = ("awaiting_mapping", "queued", "running")
PREVIEW_TIMEOUT = 30.0
# Cada vista previa ocupa un hilo y memoria de la API. `wait_for` no para el hilo, así que el
# hueco se libera cuando el hilo termina de verdad, no cuando se agota la espera.
PREVIEW_CONCURRENCY = 2
_PREVIEW_SLOTS = asyncio.Semaphore(PREVIEW_CONCURRENCY)
MAPPING_MAX_BYTES = 64 * 1024
STALE_AFTER = timedelta(hours=24)
JOB_FUNCTION = "run_import"


def job_out(job: ImportJob, progress: int | None = None) -> dict[str, Any]:
    return {
        "id": str(job.id),
        "graph_id": str(job.graph_id),
        "format": job.format_id,
        "filename": job.filename,
        "size": job.size,
        "status": job.status,
        "progress": progress if progress is not None else job.progress,
        "summary": job.summary,
        "error": job.error,
        "seq_from": job.seq_from,
        "seq_to": job.seq_to,
        "created_at": job.created_at.isoformat() if job.created_at else None,
    }


async def purge_stale(db: AsyncSession) -> None:
    """Las importaciones a medias de hace más de 24 h se cancelan y pierden el fichero."""
    limit = datetime.now(UTC) - STALE_AFTER
    await db.execute(
        update(ImportJob)
        .where(ImportJob.status.in_(ACTIVE), ImportJob.created_at < limit)
        .values(status="cancelled", data=None, finished_at=datetime.now(UTC))
    )
    await db.execute(
        update(ImportJob)
        .where(ImportJob.status.not_in(ACTIVE), ImportJob.data.is_not(None))
        .values(data=None)
    )


def preview_mem_mb() -> int:
    return get_settings().import_preview_mem_mb


def _rejected(exc: Exception) -> ImportRejected:
    if isinstance(exc, FormatError):
        return ImportRejected(422, exc.code, exc.message)
    if isinstance(exc, TimeoutError):  # también `ParseTimeout`
        return ImportRejected(422, "preview_timeout", "El fichero tarda demasiado en leerse")
    if isinstance(exc, parse_run.ParseKilled):
        return ImportRejected(422, "unreadable", str(exc))
    name = str(exc) if isinstance(exc, parse_run.ParserCrashed) else type(exc).__name__
    # un plugin que falla no debe dar 500 con su traza
    return ImportRejected(422, "unreadable", f"No se puede leer el fichero ({name})")


async def preview(
    spec: ImporterSpec,
    data: bytes,
    filename: str,
    options: dict[str, Any],
    owner: str | None = None,
    *,
    plugins_dir: Path | str | None = None,
) -> dict[str, Any]:
    """Con `plugins_dir` (la API siempre lo da) la vista previa corre en un proceso hijo con plazo
    y tope de memoria (escaneo de F8, F6), y su hueco se suelta con el hijo ya muerto. Sin él, en
    un hilo de este proceso: solo para importadores que no están en disco (pruebas)."""
    assert spec.preview_func is not None
    func = spec.preview_func
    if _PREVIEW_SLOTS.locked():
        raise ImportRejected(429, "preview_busy", "Hay demasiadas vistas previas en curso")
    if owner is not None:
        limits.gate.start_preview(owner)  # 429 import_busy: un usuario no se queda con los huecos
    await _PREVIEW_SLOTS.acquire()
    slots = _PREVIEW_SLOTS

    def _release() -> None:
        slots.release()
        if owner is not None:
            limits.gate.end_preview(owner)

    if plugins_dir is not None:
        try:
            return await parse_run.preview_isolated(
                plugins_dir=plugins_dir,
                format_id=spec.id,
                data=data,
                filename=filename,
                options=options,
                timeout=PREVIEW_TIMEOUT,
                mem_mb=preview_mem_mb(),
                tmp_dir=get_settings().dataset_tmp_dir or None,
            )
        except Exception as exc:
            raise _rejected(exc) from None
        finally:
            _release()
    src = ImportSource(data, filename, None, options)
    work = asyncio.ensure_future(asyncio.to_thread(func, src))

    def _done(f: "asyncio.Future[Any]") -> None:
        if not f.cancelled():
            f.exception()  # se da por leída: ya se contestó al cliente
        _release()

    work.add_done_callback(_done)
    try:
        pv = await asyncio.wait_for(asyncio.shield(work), PREVIEW_TIMEOUT)
    except Exception as exc:
        raise _rejected(exc) from None
    return asdict(pv)


async def create(
    db: AsyncSession,
    *,
    formats: FormatRegistry,
    user: User,
    graph: Graph,
    filename: str,
    data: bytes,
    format_id: str | None,
    options: dict[str, Any],
) -> tuple[ImportJob, dict[str, Any] | None]:
    """Guarda el fichero. Devuelve la importación y, si el formato pide mapeo, su vista previa."""
    await purge_stale(db)
    spec = formats.importers.get(format_id) if format_id else formats.importer_for(filename)
    if spec is None:
        raise ImportRejected(415, "unsupported_format", "No hay ningún importador para ese fichero")
    if not data:
        raise ImportRejected(422, "empty_file", "El fichero está vacío")
    # el bloqueo del grafo ordena dos subidas a la vez: solo una ve el grafo libre
    await db.scalar(select(Graph.id).where(Graph.id == graph.id).with_for_update())
    await _check_case(db, graph)
    busy = (
        await db.execute(
            select(ImportJob.id, ImportJob.user_id).where(
                ImportJob.graph_id == graph.id, ImportJob.status.in_(ACTIVE)
            )
        )
    ).first()
    if busy is not None:
        # su id solo a su dueño o a un administrador: otro editor no lo necesita (F8, F22)
        mine = busy.user_id == user.id or user.role == "admin"
        raise ImportRejected(409, "import_running", str(busy.id) if mine else "")
    # el bloqueo del usuario ordena las subidas a la vez: nadie cuela una pendiente de más
    await db.scalar(select(User.id).where(User.id == user.id).with_for_update())
    await _check_user_caps(db, user, spec.needs_mapping, len(data))
    pv = (
        await preview(spec, data, filename, options, str(user.id), plugins_dir=formats.root)
        if spec.needs_mapping
        else None
    )
    job = ImportJob(
        id=uuid.uuid4(),
        graph_id=graph.id,
        user_id=user.id,
        username=user.username,
        format_id=spec.id,
        filename=filename[:255],
        size=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
        data=data,
        status="awaiting_mapping" if spec.needs_mapping else "queued",
        options=options,
        summary={},
        progress=0,
    )
    db.add(job)
    return job, pv


async def _check_case(db: AsyncSession, graph: Graph) -> None:
    """Otra vez, bajo el cerrojo del grafo que la purga también toma: entre la comprobación de la
    API y aquí llega el cuerpo, y el caso pudo cerrarse o purgarse (pasada dirigida de F8)."""
    case = await db.get(Case, graph.case_id, populate_existing=True)
    if case is None or case.purged_at is not None:
        raise ImportRejected(409, "case_purged", "El caso se purgó por retención")
    if not legal_basis_ok(case):
        raise ImportRejected(403, "legal_basis_required", "El caso no tiene base jurídica válida")


async def _check_user_caps(db: AsyncSession, user: User, needs_mapping: bool, nbytes: int) -> None:
    """Topes por usuario sobre lo que guarda Postgres hasta que la importación acaba (F10)."""
    mine = ImportJob.user_id == user.id
    counts = dict(
        (
            await db.execute(
                select(ImportJob.status, func.count())
                .where(mine, ImportJob.status.in_(ACTIVE))
                .group_by(ImportJob.status)
            )
        ).all()
    )
    if needs_mapping and counts.get("awaiting_mapping", 0) >= limits.MAX_PENDING_PER_USER:
        raise limits.busy("Tienes demasiadas importaciones sin terminar: cancela alguna")
    queued = counts.get("queued", 0) + counts.get("running", 0)
    if not needs_mapping and queued >= limits.MAX_QUEUED_PER_USER:
        raise limits.busy("Tienes demasiadas importaciones en cola: espera a que acaben")
    stored = await db.scalar(
        select(func.coalesce(func.sum(ImportJob.size), 0)).where(mine, ImportJob.status.in_(ACTIVE))
    )
    if int(stored or 0) + nbytes > limits.MAX_STORED_BYTES_PER_USER:
        raise limits.busy("Tus importaciones sin acabar ocupan demasiado: espera o cancela alguna")


def check_mapping(mapping: Any) -> dict[str, Any]:
    if not isinstance(mapping, dict):
        raise ImportRejected(422, "bad_mapping", "El mapeo debe ser un objeto")
    if len(json.dumps(mapping, ensure_ascii=False)) > MAPPING_MAX_BYTES:
        raise ImportRejected(422, "bad_mapping", "El mapeo ocupa demasiado")
    return mapping


async def start(db: AsyncSession, job: ImportJob, mapping: Any) -> None:
    if job.status != "awaiting_mapping":
        raise ImportRejected(409, "not_awaiting_mapping", job.status)
    job.mapping = check_mapping(mapping)
    # el tope de cola cuenta también aquí, con el mismo bloqueo del usuario que al subir: si no,
    # subir y empezar en bucle encolaría sin fin (escaneo de F8, F17)
    await db.scalar(select(User.id).where(User.id == job.user_id).with_for_update())
    queued = await db.scalar(
        select(func.count()).where(
            ImportJob.user_id == job.user_id,
            ImportJob.status.in_(("queued", "running")),
            ImportJob.id != job.id,
        )
    )
    if int(queued or 0) >= limits.MAX_QUEUED_PER_USER:
        raise limits.busy("Tienes demasiadas importaciones en cola: espera a que acaben")
    job.status = "queued"


async def cancel(db: AsyncSession, job: ImportJob) -> bool:
    """True si estaba en marcha: el worker lo ve en Redis y deshace su transacción."""
    if job.status in ("awaiting_mapping", "queued"):
        job.status, job.data, job.finished_at = "cancelled", None, datetime.now(UTC)
        return False
    return job.status == "running"


def cancel_key(job_id: uuid.UUID | str) -> str:
    return f"import:{job_id}:cancel"


def progress_key(job_id: uuid.UUID | str) -> str:
    return f"import:{job_id}:progress"
