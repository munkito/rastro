"""Cola de jobs (arq en Redis) compartida por la API, que encola, y el worker, que ejecuta.

Los jobs van en JSON, nunca en pickle: quien pueda escribir en Redis no ejecuta código.
"""

import json
import uuid
from collections.abc import Sequence
from typing import Any

from arq.connections import ArqRedis, RedisSettings, create_pool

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


def channel(run_id: uuid.UUID | str) -> str:
    """Canal de Redis con los eventos de una ejecución (resultados, log, progreso, fin)."""
    return f"run:{run_id}:events"
