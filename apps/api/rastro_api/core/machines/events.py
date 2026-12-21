"""Canal de eventos de una ejecución de machine y encolado de `advance_machine` (F5 · E4).

El canal es `machine_run:<id>:events` (docs/api/F5.md §3). El id del job de arq lleva el
`step_seq` (`mr:<id>:<seq>`): arq no encola dos veces el mismo id mientras exista, y un avance
con un `step_seq` que ya no es el actual no hace nada (idempotencia). El barrido usa otro sufijo
para no chocar con el job que está en marcha.
"""

import json
import uuid
from collections.abc import Mapping
from typing import Any

from redis.asyncio import Redis
from redis.exceptions import RedisError

from rastro_api.logging_setup import log

ADVANCE_FUNCTION = "advance_machine"
FINAL_EVENTS = frozenset({"done", "error", "cancelled"})
MAX_PRODUCED = 10_000  # ids en `step_finished.produced`


def channel(run_id: uuid.UUID | str) -> str:
    return f"machine_run:{run_id}:events"


def dumps(event: Mapping[str, Any]) -> str:
    return json.dumps(event, separators=(",", ":"), default=str)


async def publish(redis: Redis, run_id: uuid.UUID | str, event: Mapping[str, Any]) -> None:
    try:
        await redis.publish(channel(run_id), dumps(event))
    except (RedisError, OSError) as exc:  # el estado ya está en la BD; el WebSocket se resincroniza
        log.warning("machine.publish_failed", run_id=str(run_id), error=type(exc).__name__)


def advance_job_id(run_id: uuid.UUID | str, seq: int, tag: str = "") -> str:
    return f"mr:{run_id}:{seq}{tag}"


async def enqueue_advance(pool: Any, run_id: uuid.UUID | str, seq: int, tag: str = "") -> None:
    """`pool` es un `ArqRedis` (el de la API o el `ctx["redis"]` del worker)."""
    enqueue = getattr(pool, "enqueue_job", None)
    if enqueue is None:  # un Redis sin arq (algunas pruebas): el barrido lo recogerá
        log.warning("machine.enqueue_unavailable", run_id=str(run_id))
        return
    try:
        await enqueue(ADVANCE_FUNCTION, str(run_id), seq, _job_id=advance_job_id(run_id, seq, tag))
    except (RedisError, OSError) as exc:
        log.warning("machine.enqueue_failed", run_id=str(run_id), error=type(exc).__name__)


class Outbox:
    """Lo que se hace tras confirmar la transacción: publicar eventos, encolar los jobs de las
    ejecuciones hijas, quitar de arq los cancelados y encolar el siguiente avance."""

    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []
        self.jobs: list[uuid.UUID] = []
        self.removed: list[uuid.UUID] = []
        self.advance: int | None = None  # step_seq con el que encolar advance_machine

    def emit(self, event: dict[str, Any]) -> None:
        self.events.append(event)
