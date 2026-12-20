"""Cola de jobs (arq en Redis) compartida por la API, que encola, y el worker, que ejecuta.

Los jobs van en JSON, nunca en pickle: quien pueda escribir en Redis no ejecuta código.
"""

import json
import uuid
from collections.abc import Iterable, Sequence
from typing import Any

from arq.connections import ArqRedis, RedisSettings, create_pool
from arq.constants import job_key_prefix, retry_key_prefix
from redis.exceptions import RedisError

from rastro_api.logging_setup import log

JOB_FUNCTION = "run_transform"


def job_serializer(data: dict[str, Any]) -> bytes:
    return json.dumps(data, separators=(",", ":"), default=str).encode()


def job_deserializer(raw: bytes) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(raw)
    return data


async def open_pool(redis_url: str) -> ArqRedis:
    return await create_pool(
        RedisSettings.from_dsn(redis_url),
        job_serializer=job_serializer,
        job_deserializer=job_deserializer,
    )


async def enqueue(pool: ArqRedis, job_ids: Sequence[uuid.UUID]) -> None:
    """Un job de arq por entidad, con el id de `transform_jobs` (arq no lo encola dos veces)."""
    for jid in job_ids:
        await pool.enqueue_job(JOB_FUNCTION, str(jid), _job_id=f"tj:{jid}")


REMOVE_CHUNK = 500  # ids por viaje a Redis


async def remove(pool: ArqRedis, job_ids: Iterable[uuid.UUID]) -> None:
    """Quita de arq los jobs aún en cola: su entrada en la cola, su ficha y su contador de
    reintentos (F13, F24). Un job que el worker ya tomó no está en la cola y sigue su curso; uno
    sin ficha, el worker lo descarta. Como la API cuenta en la BD el tope de jobs pendientes, lo
    que se cancela o se borra de la BD debe salir también de Redis: si no, el tope se evade."""
    ids = [f"tj:{j}" for j in job_ids]
    try:
        for start in range(0, len(ids), REMOVE_CHUNK):
            chunk = ids[start : start + REMOVE_CHUNK]
            async with pool.pipeline(transaction=False) as pipe:
                pipe.zrem(pool.default_queue_name, *chunk)
                pipe.delete(
                    *[job_key_prefix + i for i in chunk], *[retry_key_prefix + i for i in chunk]
                )
                await pipe.execute()
    except (RedisError, OSError) as exc:
        # La BD ya está confirmada: no se convierte en un 500. Lo que quede en la cola, el worker
        # lo descarta al tomarlo (el job ya no está en la BD o no está «queued»).
        log.warning("queue.remove_failed", jobs=len(ids), error=type(exc).__name__)


def channel(run_id: uuid.UUID | str) -> str:
    """Canal de Redis con los eventos de una ejecución (resultados, log, progreso, fin)."""
    return f"run:{run_id}:events"
