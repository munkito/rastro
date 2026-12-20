"""Reparto justo del worker entre usuarios (auditoría F6: F38).

La cola de arq es una sola y el worker corre `max_jobs` a la vez: sin reparto, la cola larga de un
usuario ocupa todos los huecos durante horas. Cada usuario puede tener en marcha a la vez, como
mucho, `MAX_RUNNING_PER_USER` jobs de transform; si un job llega y su usuario ya está en ese tope,
`run_transform` lo reencola con una espera corta (`arq.Retry`) y los jobs de otros usuarios pasan.
Decidido por Claude; revisable.
"""

import random
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.db.transform_models import TransformJob, TransformRun

# 3 de los 10 huecos del worker (`max_jobs`) para un mismo usuario.
MAX_RUNNING_PER_USER = 3
# Espera antes de volver a mirar un job aplazado: con algo de azar, para que una cola larga de
# jobs aplazados no despierte toda a la vez.
DEFER_MIN, DEFER_MAX = 15.0, 30.0
# Un job «en curso» desde hace más que el tiempo máximo de arq (15 min) más un margen es de un
# worker caído: no cuenta, o tres filas huérfanas bloquearían al usuario para siempre.
RUNNING_WINDOW = timedelta(minutes=30)
# Un job aplazado vuelve a la cola muchas veces: arq lo dejaría tras `max_tries` (por defecto 5).
# Con 2000 jobs en cola y 3 en marcha de 60 s, un job espera ~11 h = ~1500 aplazamientos de 30 s.
DEFER_MAX_TRIES = 5000


def now() -> datetime:
    return datetime.now(UTC)


def defer_seconds() -> float:
    return random.uniform(DEFER_MIN, DEFER_MAX)  # noqa: S311 (reparto de carga, no criptografía)


async def over_share(db: AsyncSession, user_id: uuid.UUID) -> bool:
    """True si el usuario ya tiene su parte del worker en marcha.

    Toma un cerrojo por usuario hasta el siguiente `commit`/`rollback`: quien lo pasa marca su job
    «en curso» en esa misma transacción, así dos jobs a la vez no pasan los dos el tope."""
    await db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
        {"k": f"worker_share:{user_id}"},
    )
    running = await db.scalar(
        select(func.count())
        .select_from(TransformJob)
        .join(TransformRun, TransformRun.id == TransformJob.run_id)
        .where(
            TransformRun.created_by == user_id,
            TransformJob.status == "running",
            TransformJob.started_at >= now() - RUNNING_WINDOW,
        )
    )
    return int(running or 0) >= MAX_RUNNING_PER_USER
