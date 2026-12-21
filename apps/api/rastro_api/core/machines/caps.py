"""Topes de un paso `run`/`parallel` antes de lanzarlo (F5-13): jobs de la ejecución
(`max_jobs`) y sitio en la cola del usuario (`waiting_capacity`).

Un paso con más entradas aplicables que el tope de jobs pendientes del usuario (2.000) nunca
cabría: termina en `max_jobs` en vez de esperar para siempre. Decidido por Claude; revisable.

Reparto entre usuarios (S5c; Decidido por Claude;
revisable): 5 ejecuciones activas a la vez por usuario (429 `machine_runs_limit`), 50
activaciones de triggers por usuario y 20 por grafo (429 `trigger_limit`) y 200
programaciones activas por usuario (429 `schedule_limit`).
"""

import uuid
from enum import Enum

from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.machines.state import MAX_JOBS
from rastro_api.core.transforms.runs import MAX_PENDING_JOBS_PER_USER, pending_jobs

MAX_ACTIVE_RUNS_PER_USER = 5
MAX_TRIGGERS_PER_USER = 50
MAX_TRIGGERS_PER_GRAPH = 20
MAX_SCHEDULES_PER_USER = 200  # por encima del tope de 100 por grafo, como en los triggers
MAX_TRIGGER_ROWS_PER_GRAPH = 200  # filas de `graph_triggers` por grafo, activas o no (F3)


class Fit(Enum):
    OK = "ok"
    MAX_JOBS = "max_jobs"
    FULL = "full"


async def fits(db: AsyncSession, user_id: uuid.UUID, used: int, needed: int) -> Fit:
    """¿Se pueden lanzar `needed` jobs más en una ejecución que ya lanzó `used`?

    `pending_jobs` toma el cerrojo del usuario hasta el `commit`: las ejecuciones que se creen
    en la misma transacción no compiten con otra petición del mismo usuario."""
    if used + needed > MAX_JOBS or needed > MAX_PENDING_JOBS_PER_USER:
        return Fit.MAX_JOBS
    if await pending_jobs(db, user_id) + needed > MAX_PENDING_JOBS_PER_USER:
        return Fit.FULL
    return Fit.OK
