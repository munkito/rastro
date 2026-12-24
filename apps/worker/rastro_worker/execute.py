"""Job `run_transform`: ejecuta un transform sobre una entidad y aplica su salida (ADR 0004).

Pasos: comprobar cancelación, caché, clave y cuota de la clave, ejecutar con timeout, recortar al
límite, guardar en caché, aplicar al grafo con procedencia y publicar en el canal de la ejecución.
Un fallo termina este job con error visible sin afectar a los demás del lote (F2-05).
"""

import asyncio
import uuid
from datetime import UTC, datetime
from typing import Any

from arq import Retry
from redis.asyncio import Redis
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.audit.log import record
from rastro_api.core.cases.access import READ_ONLY_GLOBAL, WRITE_CASE_ROLES, member_role
from rastro_api.core.catalog.generation import CatalogChanged
from rastro_api.core.graph.ops import CasePurged, InvalidOps, QuotaExceeded
from rastro_api.core.graph.typeinfo import type_info
from rastro_api.core.graph.validate import Problem, check_properties, check_value
from rastro_api.core.packages.runtime import refresh_ctx
from rastro_api.core.secrets import keys
from rastro_api.core.transforms import cache, quota
from rastro_api.core.transforms.apply import RawResponse, RunInfo, apply_results
from rastro_api.core.transforms.http import DEFAULT_MAX_BYTES, BlockedAddress, SafeClient
from rastro_api.core.transforms.queue import channel
from rastro_api.core.transforms.registry import TransformRegistry
from rastro_api.core.transforms.remote import is_remote, with_remotes
from rastro_api.core.transforms.remote_run import MAX_RESPONSE_BYTES, RemoteError
from rastro_api.core.transforms.runs import cancel_key, legal_basis_ok
from rastro_api.core.transforms.source_limits import ContactEmailMissing, gate_for, user_agent_for
from rastro_api.db.base import get_engine
from rastro_api.db.graph_models import Entity
from rastro_api.db.models import Case, User
from rastro_api.db.transform_models import ApiKey, TransformJob, TransformRun, TransformSettings
from rastro_api.logging_setup import log
from rastro_api.settings import get_settings
from rastro_sdk import InEntity, OutEntity, TransformSpec
from rastro_sdk.datasets import DatasetError
from rastro_sdk.errors import QuotaExhausted
from rastro_worker import fair_share, machine_hooks, purge_guard
from rastro_worker.context import WorkerContext, event_json, redact
from rastro_worker.sanitize import clean_result, clean_text
from rastro_worker.transform_sources import (
    QuotaJobFailed,
    dataset_parameters,
    datasets_for,
    source_of,
)

CANCEL_POLL = 0.5
MAX_ERROR_CHARS = 500


class JobFailed(Exception):
    """Error que se muestra al usuario tal cual (ya sin secretos)."""


class LegalBasisLost(JobFailed):
    """F2-10 en el momento de uso: el caso perdió la base jurídica entre encolar y ejecutar."""

    code = "legal_basis_required"

    def __init__(self, actor: str, case_id: uuid.UUID, transform_id: str) -> None:
        super().__init__("el caso está cerrado o con la revisión vencida (base jurídica)")
        self.actor, self.case_id, self.transform_id = actor, case_id, transform_id


async def _publish(redis: Redis, run_id: uuid.UUID, event: dict[str, Any]) -> None:
    await redis.publish(channel(run_id), event_json(event))


async def _watch_cancel(redis: Redis, run_id: uuid.UUID, wctx: WorkerContext) -> None:
    while not wctx.cancelled():
        if await redis.exists(cancel_key(run_id)):
            wctx.cancel()
            return
        await asyncio.sleep(CANCEL_POLL)


def egress_allow_for(spec: TransformSpec, state: dict[str, Any]) -> tuple[str, ...]:
    """Redes internas que puede alcanzar el cliente de este transform (F6 seg. F23).

    `RASTRO_EGRESS_ALLOW` existe para que el admin registre servidores remotos/TRX internos. Solo
    se aplica a los transforms de servidores remotos y a los que declaran `needs_egress=True`:
    los demás, en especial los que reciben una URL del usuario (`core.web.*`), conservan el
    bloqueo de redes privadas. Decidido por Claude; revisable.
    """
    if is_remote(spec) or getattr(spec, "needs_egress", False):
        return tuple(state.get("allow", ()))
    if state.get("source_stub"):
        # fuentes simuladas (solo E2E): toda petición va al stub, lo único alcanzable
        return tuple(state.get("allow", ()))
    return ()


def _has_nul(obj: Any, depth: int = 0) -> bool:
    """Postgres no guarda U+0000 en texto ni JSONB: un resultado que lo lleve se descarta."""
    if isinstance(obj, str):
        return "\x00" in obj
    if depth > 32:
        return True
    if isinstance(obj, dict):
        return any(_has_nul(k, depth + 1) or _has_nul(v, depth + 1) for k, v in obj.items())
    if isinstance(obj, list | tuple):
        return any(_has_nul(v, depth + 1) for v in obj)
    return False


def _graph_problem(r: OutEntity, catalog: Any) -> str | None:
    """Por qué el grafo rechazaría este resultado (valor o propiedades contra su tipo), o `None`.
    El alta es todo o nada: uno malo, que suele publicar el investigado (un TXT en blanco), haría
    fallar el job entero (F2 del escaneo del 23/12/2026)."""
    info = type_info(catalog, r.type_id)
    if info is None:
        return "tipo desconocido"
    try:
        check_properties(info, r.properties or {}, check_value(info, r.value))
    except Problem as exc:
        return exc.msg
    return None


def _valid_results(
    out: Any, spec: TransformSpec, known: Any, limit: int, wctx: WorkerContext
) -> list[OutEntity]:
    if not isinstance(out, list | tuple):
        raise JobFailed("el transform no devolvió una lista")
    good = []
    for r in out:
        if not isinstance(r, OutEntity) or r.type_id not in known or not isinstance(r.value, str):
            wctx.log("warning", f"resultado descartado: {type(r).__name__}")
            continue
        texts = (r.value, r.link_label, r.note, r.link_color, r.properties, r.link_properties)
        if _has_nul(texts) or _has_nul(r.attribution):
            wctx.log("warning", f"resultado descartado: {r.type_id} con el carácter nulo (U+0000)")
            continue
        clean = clean_result(r)  # sin sustitutos sueltos: Postgres no los guarda
        problem = _graph_problem(clean, known)
        if problem:
            wctx.log("warning", f"resultado descartado: {r.type_id} ({problem})")
            continue
        good.append(clean)
    if len(good) > limit:
        wctx.log("info", f"límite de {limit} resultados alcanzado ({len(good)} encontrados)")
    return good[:limit]


async def _run_spec(
    db: AsyncSession,
    redis: Redis,
    state: dict[str, Any],
    spec: TransformSpec,
    run: TransformRun,
    entity: Entity,
    keep_evidence: bool,
    job_id: uuid.UUID,
) -> tuple[list[OutEntity], WorkerContext | list[RawResponse], bool]:
    """Resultados, contexto (o huellas de la caché) y si salió de la caché."""
    key = cache.cache_key(
        spec.id,
        spec.version,
        entity.value,
        run.settings,
        str(run.case_id),
        type_id=entity.type_id,
        properties=dict(entity.properties or {}),
    )
    admin = await db.get(TransformSettings, spec.id)
    ttl = admin.cache_ttl if admin and admin.cache_ttl is not None else spec.cache_ttl
    not_before = await machine_hooks.cache_not_before(db, run.machine_run_id)  # F5-19
    if ttl > 0 and (hit := await cache.get_entry(db, key, not_before=not_before)) is not None:
        results, raws = hit
        return results[: run.limit], [RawResponse(r["sha256"], r["url"], None) for r in raws], True
    src = state.get("source")  # F6b-1: fuente del manifiesto (User-Agent, límites, atribución)
    contact = get_settings().contact_email
    try:
        agent = user_agent_for(src, contact)  # sin correo, falla antes de cualquier petición
    except ContactEmailMissing as exc:
        raise JobFailed(str(exc)) from None
    secret = None
    source = spec.requires_api_key or spec.optional_api_key
    found = await keys.resolve_key(db, state["master"], source, run.created_by) if source else None
    if spec.requires_api_key and found is None:
        raise JobFailed(f"falta la clave de API de {spec.requires_api_key}")
    if found is not None:  # con clave opcional, sin ella se corre igual (con menos cuota)
        key_id, secret = found
        row = await db.get(ApiKey, key_id)
        try:
            await quota.consume(
                redis,
                f"key:{key_id}",
                daily=row.daily_quota if row else None,
                monthly=row.monthly_quota if row else None,
            )
        except quota.QuotaExceeded as exc:
            raise JobFailed(f"cuota {exc.period} de la clave agotada ({exc.limit})") from None
    timeout = float(admin.timeout) if admin and admin.timeout else spec.timeout
    remote = is_remote(spec)  # un servidor remoto no pasa por las fuentes simuladas del E2E
    http = SafeClient(
        timeout=min(timeout, 60.0),
        rate_limit=spec.rate_limit,
        rate_key=spec.id,
        allow=egress_allow_for(spec, state),
        source_stub=None if remote else state.get("source_stub"),
        max_bytes=MAX_RESPONSE_BYTES if remote else DEFAULT_MAX_BYTES,
        gate=gate_for(src, redis),
        user_agent=agent,
    )
    wctx = WorkerContext(
        limit=run.limit,
        settings=run.settings,
        api_key=secret,
        http=http,
        keep_evidence=keep_evidence,
        job_id=str(job_id),
        publish=lambda ev: _publish(redis, run.id, ev),
        datasets=await datasets_for(db, state.get("datasets"), spec),
        contact_email=contact,
    )
    watcher = asyncio.create_task(_watch_cancel(redis, run.id, wctx))
    try:
        inp = InEntity(entity.type_id, entity.value, dict(entity.properties), str(entity.id))
        out = await asyncio.wait_for(spec.func(inp, wctx), timeout=timeout)
    except TimeoutError:
        raise JobFailed(f"tiempo agotado ({timeout:g} s)") from None
    except BlockedAddress as exc:
        raise JobFailed(blocked_error(exc.host, remote=remote)) from None
    except DatasetError as exc:  # «el conjunto de datos X aún no se ha descargado»…
        raise JobFailed(str(exc)[:MAX_ERROR_CHARS]) from None
    except QuotaExhausted as exc:  # 429/402 de la fuente o cuota propia (F6b-1 D6)
        raise QuotaJobFailed(exc) from None
    except JobFailed:
        raise
    except RemoteError as exc:
        raise JobFailed(str(exc)[:MAX_ERROR_CHARS]) from None
    except Exception as exc:
        msg = redact(f"{type(exc).__name__}: {exc}", secret)[:MAX_ERROR_CHARS]
        raise JobFailed(msg) from None
    finally:
        watcher.cancel()
        await http.aclose()
        await wctx.flush()
    results = _valid_results(out, spec, state["catalog"], run.limit, wctx)
    if ttl > 0 and not wctx.cancelled():
        raws = [{"sha256": r.sha256, "url": r.url} for r in wctx.raws]
        await cache.put(db, key, spec.id, results, ttl=ttl, raws=raws, case_id=run.case_id)
    return results, wctx, False


def blocked_error(host: str, *, remote: bool) -> str:
    """Mensaje de un destino bloqueado por la protección SSRF (escaneo de F6b-2, F4).

    A un analista no se le dice que el nombre resuelve a una dirección interna: le llega lo mismo
    que con cualquier fallo de conexión. Un servidor remoto o TRX, que solo configura un
    administrador, sí lo dice.
    """
    return f"destino bloqueado: {host}" if remote else f"no se pudo contactar con {host}"


async def _apply_current(
    db: AsyncSession, ctx: dict[str, Any], catalog: Any, results: list[OutEntity], **kw: Any
) -> tuple[Any, int]:
    """`apply_results` con el catálogo del job, y cuántos resultados entraron. Si entretanto se
    instaló o desinstaló un paquete (F6 · E5), recarga y aplica con el catálogo nuevo lo que siga
    existiendo: el transform corrió con el que tenía al empezar, pero en el grafo no entra un
    tipo que ya no está."""
    try:
        return await apply_results(db, results=results, catalog=catalog, **kw), len(results)
    except CatalogChanged:
        await db.rollback()
    await refresh_ctx(ctx, force=True)
    catalog = ctx["catalog"]
    kept = [r for r in results if r.type_id in catalog]
    if len(kept) < len(results):
        log.warning("transform.types_gone", dropped=len(results) - len(kept))
    return await apply_results(db, results=kept, catalog=catalog, **kw), len(kept)


async def still_allowed(db: AsyncSession, user: User | None, case: Case | None) -> bool:
    """El autor del run puede seguir escribiendo en el caso al empezar el job: entre encolar y
    ejecutar pudo desactivarse, perder el rol o salir del caso (pista del escaneo F6)."""
    if user is None or case is None or user.disabled:
        return False
    if user.role == "admin":
        return True
    role = await member_role(db, case.id, user.id)
    return user.role not in READ_ONLY_GLOBAL and role in WRITE_CASE_ROLES


def _is_admin_only(spec: TransformSpec, key: str) -> bool:
    """Un setting desconocido para el spec se trata como secreto: más vale callar de más."""
    decl = spec.settings.get(key)
    return decl is None or bool(decl.get("admin_only"))


async def run_transform(ctx: dict[str, Any], job_id: str) -> str:
    """Punto de entrada de arq. Devuelve el estado final del job."""
    redis: Redis = ctx["redis"]
    await refresh_ctx(ctx)  # paquetes instalados o desinstalados (F6 · E5)
    # el job sigue con el catálogo y el registro que tenía al empezar (ctx es de todos los jobs)
    registry: TransformRegistry = ctx["registry"]
    catalog = ctx["catalog"]
    jid = uuid.UUID(job_id)
    async with AsyncSession(get_engine(), expire_on_commit=False) as db:
        job = await db.get(TransformJob, jid, with_for_update=True)
        if job is None or job.status != "queued":
            return job.status if job else "missing"
        run = await db.get(TransformRun, job.run_id)
        assert run is not None
        run_id = run.id
        if await redis.exists(cancel_key(run.id)):
            return await finish(db, redis, run_id, jid, "cancelled")
        if await fair_share.over_share(db, run.created_by):
            await db.rollback()  # suelta el cerrojo; el job sigue «queued»
            raise Retry(defer=fair_share.defer_seconds())
        job.status, job.started_at = "running", datetime.now(UTC)
        if run.status == "queued":
            run.status = "running"
        await db.commit()
        await _publish(redis, run.id, {"type": "job", "job_id": job_id, "status": "running"})
        registry = await with_remotes(
            db, registry, master=ctx["master"], case_id=run.case_id, only=run.transform_id
        )
        spec = registry.get(run.transform_id)
        entity = await db.get(Entity, job.input_entity_id)
        case = await db.get(Case, run.case_id)
        user = await db.get(User, run.created_by)
        try:
            if case is not None and case.purged_at is not None:  # F8-03: sin consultar la fuente
                raise CasePurged
            if not await still_allowed(db, user, case):
                raise JobFailed("el usuario ya no tiene acceso de escritura al caso")
            if spec is None or run.transform_id not in await registry.enabled_ids(db):
                raise JobFailed("el transform ya no está instalado o está desactivado")
            # F2-10 también al ejecutar: el caso pudo cerrarse o vencer su revisión tras encolar
            if spec.personal_data and case and user and not legal_basis_ok(case):
                raise LegalBasisLost(user.username, case.id, spec.id)
            if entity is None or entity.graph_id != run.graph_id:
                raise JobFailed("la entidad de entrada ya no existe")
            source = source_of(registry, spec)
            state = {**ctx, "catalog": catalog, "source": source}
            results, origin, cached = await _run_spec(
                db, redis, state, spec, run, entity, bool(case and case.keep_evidence), jid
            )
            wctx = origin if isinstance(origin, WorkerContext) else None
            raws = wctx.raws if wctx is not None else origin if isinstance(origin, list) else []
            if wctx is not None and wctx.cancelled():
                return await finish(db, redis, run_id, jid, "cancelled")
            # la procedencia la leen visores, exportaciones y agentes: sin settings `admin_only`
            public = {k: v for k, v in run.settings.items() if not _is_admin_only(spec, k)}
            params = {**public, **dataset_parameters(wctx.datasets if wctx else None)}
            info = RunInfo(
                run.id,
                jid,
                run.graph_id,
                user.username if user else "?",
                params,
                attribution=source.attribution if source else None,
            )
            # se leen antes de aplicar: con un catálogo nuevo la fila puede quedar caducada
            mrun_id, mstep, graph_id = run.machine_run_id, run.machine_step, run.graph_id
            case_id = run.case_id
            input_entity = {"id": str(entity.id), "x": entity.x, "y": entity.y}
            applied, n_results = await _apply_current(
                db,
                ctx,
                catalog,
                results,
                spec=spec,
                info=info,
                input_entity=input_entity,
                raws=raws,
            )
            if applied is None and await purge_guard.case_purged(db, case_id):
                raise CasePurged  # sin resultados no pasó por `submit_ops`: se deshace la caché
            job.cached, job.results = cached, n_results
            await machine_hooks.record_applied(db, mrun_id, mstep, applied)  # F5: alcance
            await db.commit()
            if applied is not None:
                await _publish(
                    redis,
                    run_id,
                    {
                        "type": "ops",
                        "job_id": job_id,
                        "version": applied.outcome.version,
                        "ops": applied.committed,
                    },
                )
                await machine_hooks.ops_hint(redis, mrun_id, graph_id, applied)
            return await finish(db, redis, run_id, jid, "done")
        except LegalBasisLost as exc:
            await db.rollback()
            record(  # como el rechazo al lanzar; `finish` lo confirma con el job
                db,
                actor=exc.actor,
                action="transform.rejected",
                case_id=exc.case_id,
                target=exc.transform_id,
                details={"reason": exc.code, "stage": "worker", "job_id": job_id},
            )
            return await finish(db, redis, run_id, jid, "error", str(exc), error_code=exc.code)
        except JobFailed as exc:
            await db.rollback()
            return await finish(db, redis, run_id, jid, "error", str(exc))
        except CasePurged:  # se purgó mientras corría: el resultado se descarta (F8-03)
            await db.rollback()
            msg = "el caso se purgó por retención"
            return await finish(db, redis, run_id, jid, "error", msg, error_code="case_purged")
        except QuotaJobFailed as exc:
            await db.rollback()
            return await finish(
                db, redis, run_id, jid, "error", str(exc),
                error_code="source_quota", retry_after=exc.retry_after,
            )  # fmt: skip
        except (InvalidOps, QuotaExceeded) as exc:
            await db.rollback()
            msg = "el grafo está lleno" if isinstance(exc, QuotaExceeded) else "resultado no válido"
            log.warning("transform.apply_failed", job_id=job_id, error=type(exc).__name__)
            return await finish(db, redis, run_id, jid, "error", msg)
        except Exception as exc:  # un job nunca se queda en 'running' (F6 seg. F40)
            await db.rollback()
            log.error("transform.unexpected", job_id=job_id, error=type(exc).__name__)
            return await finish(db, redis, run_id, jid, "error", "error interno al aplicar")


async def finish(
    db: AsyncSession,
    redis: Redis,
    run_id: uuid.UUID,
    job_id: uuid.UUID,
    status: str,
    error: str | None = None,
    *,
    error_code: str | None = None,
    retry_after: int | None = None,
) -> str:
    """Cierra el job y, si era el último, la ejecución. Publica los dos eventos."""
    # Postgres no guarda U+0000 ni sustitutos sueltos (un servidor remoto puede mandarlos).
    error = clean_text(error).replace("\x00", "") if error else error
    error = await purge_guard.scrub_error(db, run_id, error, error_code)  # antes del job: orden
    job = await db.get(TransformJob, job_id, with_for_update=True, populate_existing=True)
    if job is None:  # se borró el grafo (y con él el job) mientras corría
        await db.rollback()
        return "missing"
    job.status, job.error, job.finished_at = status, error, datetime.now(UTC)
    job.error_code, job.retry_after = error_code, retry_after
    cached, results = job.cached, job.results
    row = (
        await db.execute(
            update(TransformRun)
            .where(TransformRun.id == run_id)
            .values(
                finished=TransformRun.finished + 1,
                failed=TransformRun.failed + (1 if status == "error" else 0),
            )
            .returning(
                TransformRun.finished, TransformRun.total, TransformRun.status, TransformRun.failed
            )
        )
    ).one()
    done = row.finished >= row.total
    final = row.status
    if done and row.status in ("queued", "running"):
        final = "done"
        await db.execute(
            update(TransformRun)
            .where(TransformRun.id == run_id)
            .values(status="done", finished_at=datetime.now(UTC))
        )
    await db.commit()
    await _publish(
        redis,
        run_id,
        {
            "type": "job",
            "job_id": str(job_id),
            "status": status,
            "cached": cached,
            "results": results,
            "error": error,
            "error_code": error_code,
            "retry_after": retry_after,
        },
    )
    if done:
        await _publish(
            redis,
            run_id,
            {"type": "done", "status": final, "finished": row.finished, "failed": row.failed},
        )
        await machine_hooks.on_run_finished(db, redis, run_id)  # F5: avanza la machine
    return status
