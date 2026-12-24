"""Configuración de arq: el worker ejecuta transforms (ADR 0004), importaciones (ADR 0011) e
informes (F4b)."""

from typing import Any, ClassVar

from arq import func
from arq.connections import RedisSettings

from rastro_api.core.catalog import load_catalog_service
from rastro_api.core.datasets.registry import load_dataset_registry
from rastro_api.core.formats.registry import load_format_registry
from rastro_api.core.packages.runtime import CatalogRuntime
from rastro_api.core.reports.registry import load_report_registry
from rastro_api.core.secrets.crypto import load_master_key
from rastro_api.core.transforms.queue import job_deserializer, job_serializer
from rastro_api.core.transforms.registry import load_registry
from rastro_api.db.base import get_engine, init_engine
from rastro_api.logging_setup import configure_logging, log
from rastro_api.settings import get_settings
from rastro_worker import datasets_tick, retention_tick
from rastro_worker.datasets_job import JOB_TIMEOUT, fail_running_datasets, refresh_dataset
from rastro_worker.execute import run_transform
from rastro_worker.fair_share import DEFER_MAX_TRIES
from rastro_worker.imports import SLOT_KEY, USER_SLOT_KEY, run_import
from rastro_worker.machine_tick import cron_job
from rastro_worker.machines import advance_machine
from rastro_worker.recovery import fail_running_jobs, fail_running_transform_jobs
from rastro_worker.reports import run_report
from rastro_worker.webhook_job import deliver_webhook


async def ping(ctx: dict[str, Any]) -> str:
    return "pong"


async def release_import_slots(redis: Any) -> None:
    """Suelta los huecos de importación que quedaron en Redis: con un único worker por
    despliegue (`recovery.py`), son de un proceso que ya no existe y, si no, bloquean todas las
    importaciones hasta su caducidad (`SLOT_TTL`, pista 14 del escaneo de F8)."""
    keys = [SLOT_KEY, *[k async for k in redis.scan_iter(match=USER_SLOT_KEY + "*", count=500)]]
    await redis.delete(*keys)


async def startup(ctx: dict[str, Any]) -> None:
    settings = get_settings()
    configure_logging(settings.log_level)
    init_engine(settings.database_url)
    ctx["master"] = load_master_key(settings.master_key.get_secret_value())
    ctx["catalog"] = load_catalog_service(settings.plugins_dir)
    ctx["registry"] = load_registry(ctx["catalog"], settings.plugins_dir)
    # paquetes instalados (F6 · E5): de la BD, recargados al empezar cada job si cambiaron
    ctx["catalog_rt"] = rt = CatalogRuntime(
        ctx["catalog"],
        ctx["registry"],
        plugins_dir=settings.plugins_dir,
        check_seconds=settings.catalog_check_seconds,
    )
    await rt.refresh(force=True)
    ctx["catalog"], ctx["registry"] = rt.catalog, rt.registry
    ctx["formats"] = load_format_registry(settings.plugins_dir)
    ctx["reports"] = load_report_registry(settings.plugins_dir)
    ctx["datasets"] = load_dataset_registry(  # F6b-1 (ADR 0015)
        settings.plugins_dir, max_bytes_ceiling=settings.dataset_max_bytes
    )
    ctx["allow"] = tuple(settings.egress_allow)
    ctx["source_stub"] = settings.source_stub or None
    if settings.contact_email_invalid:  # F6b-1 D4: se ignora y las fuentes que lo piden fallan
        log.warning("settings.contact_email_invalid", note="RASTRO_CONTACT_EMAIL no es un correo")
    if ctx["source_stub"]:
        log.warning("worker.source_stub", url=ctx["source_stub"], note="fuentes simuladas (E2E)")
    await fail_running_jobs()
    await release_import_slots(ctx["redis"])
    await fail_running_datasets()  # F6b-1: un conjunto «en curso» no se queda así para siempre
    await fail_running_transform_jobs(ctx["redis"])  # F5: las machines no esperan a huérfanos
    # arq pone en ctx["redis"] su propio cliente: sirve también para publicar eventos
    log.info("worker.started", transforms=len(ctx["registry"]))


async def shutdown(ctx: dict[str, Any]) -> None:
    await get_engine().dispose()


class WorkerSettings:
    functions: ClassVar[list[Any]] = [
        ping,
        # los aplazamientos por reparto justo (F38) cuentan como intentos: más margen que el resto
        func(run_transform, max_tries=DEFER_MAX_TRIES),
        run_import,
        run_report,
        advance_machine,  # F5
        deliver_webhook,  # F5 · E6
        # F6b-1 (ADR 0015): su plazo cubre la espera del turno y el plazo total de la actualización
        func(refresh_dataset, timeout=JOB_TIMEOUT),
    ]
    cron_jobs: ClassVar[list[Any]] = [
        cron_job(get_settings().machine_tick_seconds),  # F5
        datasets_tick.cron_job(),  # F6b-1
        retention_tick.cron_job(),  # F8 (F8-02 y F8-03)
    ]
    on_startup = startup
    on_shutdown = shutdown
    redis_settings = RedisSettings.from_dsn(get_settings().redis_url)
    health_check_interval = 10
    max_jobs = 10
    job_timeout = 15 * 60
    # nadie lee el resultado de un job (el estado vive en la BD): arq no lo guarda en Redis (F39)
    keep_result = 0
    max_tries = 1  # un job que falla no se repite solo: el error se ve en el panel de salida
    job_serializer = staticmethod(job_serializer)
    job_deserializer = staticmethod(job_deserializer)
