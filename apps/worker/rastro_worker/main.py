"""Configuración de arq. En F0 solo hay un job de comprobación de salud."""

from typing import Any, ClassVar

from arq.connections import RedisSettings

from rastro_api.logging_setup import configure_logging, log
from rastro_api.settings import get_settings


async def ping(ctx: dict[str, Any]) -> str:
    return "pong"


async def startup(ctx: dict[str, Any]) -> None:
    configure_logging(get_settings().log_level)
    log.info("worker.started")


class WorkerSettings:
    functions: ClassVar[list[Any]] = [ping]
    on_startup = startup
    redis_settings = RedisSettings.from_dsn(get_settings().redis_url)
    health_check_interval = 10
