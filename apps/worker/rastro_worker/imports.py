"""Importación en el worker (F4a-PLAN §1.2, ADR 0011): analiza el fichero y lo aplica al grafo.

El análisis corre en un proceso hijo con plazo y tope de memoria (F8-07, `parse_run`): si se pasa,
se mata y la importación termina en error. La escritura va en una sola transacción: o entra
la importación entera o nada. Como mucho `MAX_PARALLEL` importaciones a la vez en todo el worker,
para no quitar sitio a los transforms.
"""

import asyncio
import contextlib
import re
import time
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import undefer

from rastro_api.core.audit.log import record
from rastro_api.core.catalog.generation import CatalogChanged
from rastro_api.core.catalog.service import default_plugins_dir
from rastro_api.core.graph.model import MAX_ENTITIES_PER_GRAPH, MAX_LINKS_PER_GRAPH, ts
from rastro_api.core.graph.ops import CasePurged, InvalidOps, QuotaExceeded, VersionConflict
from rastro_api.core.imports import jobs
from rastro_api.core.imports.apply import apply_import, free_space
from rastro_api.core.imports.build import TooMany, build
from rastro_api.core.imports.parse_run import (
    ParseKilled,
    ParserCrashed,
    ParseTimeout,
    output_cap,
    parse_isolated,
)
from rastro_api.core.machines.perms import can_write
from rastro_api.core.packages.runtime import refresh_ctx
from rastro_api.core.transforms.runs import legal_basis_ok
from rastro_api.db.base import get_engine
from rastro_api.db.graph_models import Entity, Link
from rastro_api.db.import_models import ImportJob
from rastro_api.db.models import Case, Graph, User
from rastro_api.logging_setup import log
from rastro_api.settings import get_settings
from rastro_sdk.formats import ImporterSpec, ParsedGraph
from rastro_sdk.safe_io import FormatError

MAX_PARALLEL = 2
# Huecos que un mismo usuario puede tener a la vez: con 2 en total, uno no acapara los dos
# mientras otros esperan (auditoría S5e, F15). Decidido por Claude; revisable.
MAX_PER_USER = 1
MAX_IMPORT_ENTITIES = 100_000
MAX_IMPORT_LINKS = 200_000
INTERRUPTED = "El trabajo se interrumpió (tiempo máximo o reinicio del worker)"
SLOT_KEY = "imports:slots"
# caducidad del hueco: más que el plazo máximo del análisis (900 s) más la escritura
SLOT_TTL = 1200
USER_SLOT_KEY = "imports:slots:user:"
_SLOT_USERS: dict[str, str] = {}  # importación -> usuario, para soltar también su cuota


# Análisis en curso, por id de importación: mientras haya `MAX_PARALLEL` vivos no se arranca otro
# (F18), y el hueco de Redis se suelta cuando el proceso hijo ya está muerto.
# Decidido por Claude; revisable.
_LIVE_PARSES: dict[str, "asyncio.Future[Any]"] = {}
_BG: set["asyncio.Future[Any]"] = set()  # tareas sueltas: sin referencia las recoge el GC
_ORPHANS: set[str] = set()  # importaciones que ya salieron de `run_import` con su hilo vivo


class Cancelled(Exception):
    pass


class NoLegalBasis(Exception):
    pass


class LostAccess(Exception):
    pass


async def _finish(
    job_id: uuid.UUID,
    status: str,
    *,
    error: str | None = None,
    summary: dict[str, Any] | None = None,
    audit_error: str | None = None,
) -> None:
    """`audit_error`: lo que va a la auditoría si no es `error` (que el usuario sí ve). La
    auditoría sobrevive a la purga del caso: nunca un texto que pueda citar el fichero."""
    async with AsyncSession(get_engine(), expire_on_commit=False) as db:
        job = await db.get(ImportJob, job_id, with_for_update=True)
        if job is None:
            return
        if job.status == "cancelled" and status != "cancelled":
            status = "cancelled"
        job.status, job.data, job.finished_at = status, None, datetime.now(UTC)
        job.error = error[:500] if error else None
        if summary is not None:
            job.summary = summary
        job.progress = 100 if status == "done" else job.progress
        if status == "error":
            graph = await db.get(Graph, job.graph_id)
            record(
                db,
                actor=job.username,
                action="graph.import_failed",
                case_id=graph.case_id if graph else None,
                target=str(job.graph_id),
                details={
                    "import_id": str(job.id),
                    "format": job.format_id,
                    "error": (audit_error or job.error or "")[:200],
                },
            )
        await db.commit()


_ACQUIRE = """
local now = tonumber(ARGV[1])
redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', now)
redis.call('ZREMRANGEBYSCORE', KEYS[2], '-inf', now)
if redis.call('ZSCORE', KEYS[1], ARGV[2]) then return 1 end
if redis.call('ZCARD', KEYS[1]) >= tonumber(ARGV[4]) then return 0 end
if tonumber(ARGV[5]) > 0 and redis.call('ZCARD', KEYS[2]) >= tonumber(ARGV[5]) then
  return 0
end
redis.call('ZADD', KEYS[1], now + tonumber(ARGV[3]), ARGV[2])
redis.call('ZADD', KEYS[2], now + tonumber(ARGV[3]), ARGV[2])
return 1
"""


async def _slot(redis: Any, import_id: str, user: str = "") -> bool:
    """Un hueco por importación: miembro de un conjunto ordenado con su caducidad, y otro por
    usuario con la misma caducidad para su cuota. Si el worker muere con el hueco cogido, caduca
    solo; pedir hueco y no obtenerlo no toca nada (antes cada reintento renovaba la caducidad de
    un contador y la fuga duraba para siempre)."""
    ok = await redis.eval(
        _ACQUIRE,
        2,
        SLOT_KEY,
        USER_SLOT_KEY + user,
        time.time(),
        import_id,
        SLOT_TTL,
        MAX_PARALLEL,
        MAX_PER_USER if user else 0,  # sin usuario, sin cuota
    )
    if ok:
        _SLOT_USERS[import_id] = user
    return bool(ok)


async def _can_start(redis: Any, import_id: str, user: str = "") -> bool:
    if len(_LIVE_PARSES) >= MAX_PARALLEL:
        return False
    return await _slot(redis, import_id, user)


async def _zrem(redis: Any, import_id: str) -> None:
    user = _SLOT_USERS.pop(import_id, None)
    await redis.zrem(SLOT_KEY, import_id)
    if user is not None:
        await redis.zrem(USER_SLOT_KEY + user, import_id)


async def _release_slot(redis: Any, import_id: str) -> None:
    """Libera el hueco, salvo que el análisis siga vivo: entonces lo hará él al acabar."""
    if import_id in _LIVE_PARSES:
        _ORPHANS.add(import_id)
        return
    await _zrem(redis, import_id)


def _parse_ended(redis: Any, import_id: str, work: "asyncio.Future[Any]") -> None:
    _LIVE_PARSES.pop(import_id, None)
    if not work.cancelled():
        work.exception()  # se da por leída: el resultado ya se descartó
    if import_id in _ORPHANS:
        _ORPHANS.discard(import_id)
        task = asyncio.ensure_future(_zrem(redis, import_id))
        _BG.add(task)
        task.add_done_callback(_BG.discard)


async def _in_thread(key: str, redis: Any, fn: Any, *args: Any, **kwargs: Any) -> Any:
    """`fn` en un hilo que cuenta como análisis vivo hasta que el hilo acaba de verdad. Si arq
    cancela `run_import` durante `build`, el hilo sigue y su memoria también: el hueco no se
    suelta hasta entonces y no arranca otra importación en su lugar (pasada dirigida de F8)."""
    loop = asyncio.get_running_loop()
    ended: asyncio.Future[Any] = loop.create_future()

    def _ended() -> None:
        if not ended.done():
            ended.set_result(None)

    def run() -> Any:
        try:
            return fn(*args, **kwargs)
        finally:
            with contextlib.suppress(RuntimeError):  # el bucle ya se cerró (apagado)
                loop.call_soon_threadsafe(_ended)

    _LIVE_PARSES[key] = ended
    ended.add_done_callback(lambda f: _parse_ended(redis, key, f))
    return await loop.run_in_executor(None, run)


async def _queued_owner(job_id: uuid.UUID) -> str | None:
    """El usuario de la importación si sigue en cola; `None` si se canceló o ya no existe."""
    async with AsyncSession(get_engine()) as db:
        job = await db.get(ImportJob, job_id)
        return str(job.user_id) if job is not None and job.status == "queued" else None


async def _abort_running(job_id: uuid.UUID) -> None:
    async with AsyncSession(get_engine()) as db:
        job = await db.get(ImportJob, job_id)
        running = job is not None and job.status == "running"
    if running:
        await _finish(job_id, "error", error=INTERRUPTED)


async def run_import(ctx: dict[str, Any], import_id: str) -> str:
    redis = ctx["redis"]
    job_id = uuid.UUID(import_id)
    owner = await _queued_owner(job_id)
    if owner is None:  # cancelada o ya hecha: no se reencola ni coge hueco
        return "skipped"
    if not await _can_start(redis, import_id, owner):
        # sin sitio: se vuelve a encolar dentro de unos segundos (arq conserva el mismo id)
        await ctx["redis"].enqueue_job(
            "run_import", import_id, _defer_by=5, _job_id=f"imp:{import_id}:{uuid.uuid4().hex[:8]}"
        )
        return "deferred"
    try:
        return await _run(ctx, job_id)
    except asyncio.CancelledError:  # tiempo máximo de arq o apagado: no se queda «en curso»
        await asyncio.shield(_abort_running(job_id))
        raise
    finally:
        await _release_slot(redis, import_id)


async def _parse(ctx: dict[str, Any], job: ImportJob) -> ParsedGraph:
    formats = ctx["formats"]
    spec: ImporterSpec | None = formats.importers.get(job.format_id)
    if spec is None:
        raise FormatError("unsupported_format", "El formato ya no está instalado")
    assert job.data is not None
    settings = get_settings()
    key = str(job.id)
    work = asyncio.ensure_future(
        parse_isolated(
            plugins_dir=getattr(formats, "root", None) or default_plugins_dir(),
            format_id=spec.id,
            data=job.data,
            filename=job.filename,
            mapping=job.mapping,
            options=dict(job.options or {}),
            timeout=settings.import_parse_seconds,
            mem_mb=settings.import_parse_mem_mb,
            max_output_bytes=output_cap(),
            tmp_dir=settings.dataset_tmp_dir or None,
        )
    )
    _LIVE_PARSES[key] = work
    work.add_done_callback(lambda f: _parse_ended(ctx["redis"], key, f))
    # si `run_import` se cancela, se cancela el análisis: `run_child` mata al hijo
    parsed: ParsedGraph = await work
    return parsed


async def _run(ctx: dict[str, Any], job_id: uuid.UUID) -> str:
    redis = ctx["redis"]
    await refresh_ctx(ctx)  # paquetes instalados o desinstalados (F6 · E5)
    async with AsyncSession(get_engine(), expire_on_commit=False) as db:
        job = await db.get(
            ImportJob, job_id, with_for_update=True, options=[undefer(ImportJob.data)]
        )
        if job is None or job.status != "queued" or job.data is None:
            return "skipped"
        job.status = "running"
        await db.commit()
    try:
        parsed = await _parse(ctx, job)
    except FormatError as exc:  # el mensaje puede citar el fichero (nombres de miembros, valores)
        code = re.sub(r"[^a-z0-9_]", "", str(exc.code).lower())[:64]
        await _finish(job_id, "error", error=exc.message, audit_error=f"Formato no válido ({code})")
        return "error"
    except (ParseTimeout, ParseKilled) as exc:  # el hijo ya está muerto
        log.warning("import.parse_killed", import_id=str(job_id), error=type(exc).__name__)
        await _finish(job_id, "error", error=str(exc))
        return "error"
    except ParserCrashed as exc:  # solo el tipo: el texto podría llevar valores del fichero
        log.warning("import.parse_failed", import_id=str(job_id), error=str(exc))
        await _finish(job_id, "error", error=f"No se puede leer el fichero ({exc})")
        return "error"
    except Exception as exc:  # un fallo del worker al lanzar o leer el hijo no lo tumba
        log.exception("import.parse_failed", import_id=str(job_id))
        await _finish(job_id, "error", error=f"No se puede leer el fichero ({type(exc).__name__})")
        return "error"

    async def progress(pct: int) -> None:
        await redis.set(jobs.progress_key(job_id), str(pct), ex=3600)
        if await redis.get(jobs.cancel_key(job_id)):
            raise Cancelled

    try:
        summary = await _apply(ctx, job, parsed, progress)
    except Cancelled:
        await _finish(job_id, "cancelled")
        return "cancelled"
    except CatalogChanged:
        await refresh_ctx(ctx, force=True)
        msg = "Se instaló o desinstaló un paquete durante la importación: vuelve a lanzarla"
        await _finish(job_id, "error", error=msg)
        return "error"
    except CasePurged:  # se purgó mientras se importaba: no entra nada (F8-03)
        await _finish(
            job_id, "error", error="El caso se purgó por retención: importación no aplicada"
        )
        return "error"
    except NoLegalBasis:
        await _finish(job_id, "error", error="El caso ya no tiene base jurídica válida")
        return "error"
    except LostAccess:
        msg = "El autor ya no tiene permiso de escritura en el caso: importación no aplicada"
        await _finish(job_id, "error", error=msg)
        return "error"
    except TooMany as exc:
        await _finish(job_id, "error", error=f"Demasiado para un grafo: {exc}")
        return "error"
    except (InvalidOps, QuotaExceeded, VersionConflict) as exc:
        log.warning("import.rejected", import_id=str(job_id), error=type(exc).__name__)
        await _finish(
            job_id, "error", error="El grafo no admite la importación (cupo o datos no válidos)"
        )
        return "error"
    except Exception as exc:  # sin esto, la importación quedaría «en curso» y bloquearía el grafo
        log.exception("import.apply_failed", import_id=str(job_id))
        await _finish(
            job_id, "error", error=f"No se pudo aplicar la importación ({type(exc).__name__})"
        )
        return "error"
    try:
        await _finish(job_id, "done", summary=summary)
    except Exception:  # sin esto, la importación quedaría «en curso» para siempre
        log.exception("import.finish_failed", import_id=str(job_id))
        await _finish(
            job_id,
            "error",
            error="Los datos entraron, pero no se pudo guardar el resumen de la importación",
        )
        return "error"
    return "done"


async def _check_author(db: AsyncSession, job: ImportJob, case: Case) -> None:
    """Quien subió el fichero sigue pudiendo escribir en el caso (S5e F12): se mira al aplicar,
    no solo al subir, con los mismos criterios que las machines (`can_write`). El usuario y el
    caso se releen de la BD (`populate_existing`): la segunda vez, el de la sesión sería el de la
    primera y no vería que lo desactivaron o lo degradaron entretanto (escaneo de F8, F18)."""
    await db.refresh(case)
    if not legal_basis_ok(case):
        raise NoLegalBasis
    user = await db.get(User, job.user_id, populate_existing=True)
    if not await can_write(db, user, case):
        raise LostAccess


async def _apply(
    ctx: dict[str, Any], job: ImportJob, parsed: ParsedGraph, progress: Any
) -> dict[str, Any]:
    async with AsyncSession(get_engine(), expire_on_commit=False) as db:
        graph = await db.get(Graph, job.graph_id)
        case = await db.get(Case, graph.case_id) if graph else None
        if graph is None or case is None:
            raise Cancelled
        if not legal_basis_ok(case):  # el caso pudo cerrarse entre empezar y ejecutar
            raise NoLegalBasis
        await _check_author(db, job, case)
        n_ent = await db.scalar(
            select(func.count()).select_from(Entity).where(Entity.graph_id == graph.id)
        )
        n_lnk = await db.scalar(
            select(func.count()).select_from(Link).where(Link.graph_id == graph.id)
        )
        now = ts(datetime.now(UTC))
        rec = {
            "transform_id": f"import.{job.format_id}",
            "transform_version": "1",
            "run_id": str(job.id),
            "input_entity_id": None,
            "parameters": {"filename": job.filename, "format": job.format_id},
            "executed_by": job.username,
            "executed_at": now,
            "source_name": f"Importado de {job.filename}"[:200],
            "source_url": None,
            "raw_response_sha256": job.sha256,
            "raw_response_ref": None,
        }
        # fuera del bucle de eventos: con cientos de miles de elementos bloquearía a los demás
        built = await _in_thread(
            str(job.id),
            ctx["redis"],
            build,
            parsed,
            ctx["catalog"],
            record=rec,
            origin=await free_space(db, graph.id),
            max_entities=min(MAX_IMPORT_ENTITIES, MAX_ENTITIES_PER_GRAPH - int(n_ent or 0)),
            max_links=min(MAX_IMPORT_LINKS, MAX_LINKS_PER_GRAPH - int(n_lnk or 0)),
        )
        await _check_author(db, job, case)  # otra vez: el análisis y `build` pueden tardar
        out = await apply_import(
            db,
            job_id=job.id,
            graph_id=graph.id,
            built=built,
            evidences=parsed.evidences,
            keep_evidence=case.keep_evidence,
            filename=job.filename,
            catalog=ctx["catalog"],
            author=f"import:{job.username}"[:64],
            progress=progress,
        )
        summary = {
            "entities_created": out.entities_created,
            "entities_merged": out.entities_merged,
            "links_created": out.links_created,
            "links_merged": out.links_merged,
            "skipped_count": built.skipped_count,
            "skipped": built.skipped,
            "warnings": (built.warnings + out.warnings)[:50],
            "evidences_kept": out.evidences_kept,
            "evidences_dropped": out.evidences_dropped,
        }
        row = await db.get(ImportJob, job.id, with_for_update=True)
        if row is None or row.status == "cancelled":
            raise Cancelled
        row.seq_from, row.seq_to = out.seq_from, out.seq_to
        record(
            db,
            actor=job.username,
            action="graph.import",
            case_id=graph.case_id,
            target=str(graph.id),
            details={
                "graph_id": str(graph.id),
                "import_id": str(job.id),
                "format": job.format_id,
                # sin el nombre del fichero: puede llevar el de una persona y la auditoría
                # sobrevive a la purga (pasada dirigida de F8); el hash lo identifica
                "sha256": job.sha256,
                "bytes": job.size,
                **{k: v for k, v in summary.items() if isinstance(v, int)},
            },
        )
        await db.commit()
        return summary
