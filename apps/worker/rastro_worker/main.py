"""Configuración de arq. En F0 solo hay un job de comprobación de salud."""

import json
from typing import Any, ClassVar

from arq.connections import RedisSettings

from rastro_api.logging_setup import configure_logging, log
from rastro_api.settings import get_settings


async def ping(ctx: dict[str, Any]) -> str:
    return "pong"


async def startup(ctx: dict[str, Any]) -> None:
    configure_logging(get_settings().log_level)
    log.info("worker.started")


def job_serializer(data: dict[str, Any]) -> bytes:
    """JSON en vez de pickle: quien pueda escribir en Redis no puede ejecutar código aquí."""
    return json.dumps(data, separators=(",", ":"), default=str).encode()


def job_deserializer(raw: bytes) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(raw)
    return data


class WorkerSettings:
    functions: ClassVar[list[Any]] = [ping]
    on_startup = startup
    redis_settings = RedisSettings.from_dsn(get_settings().redis_url)
    health_check_interval = 10
    job_serializer = staticmethod(job_serializer)
    job_deserializer = staticmethod(job_deserializer)
