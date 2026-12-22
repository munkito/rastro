"""Barrido de los conjuntos de datos (F6b-1 D2, ADR 0015): cron de arq cada 5 min.

Reservado por E1a: registrado en `WorkerSettings` y sin trabajo todavía. E1b lo completa: con
un cerrojo consultivo (`pg_try_advisory_lock`), registra los conjuntos de los paquetes activos y
encola `refresh_dataset` de los encendidos y vencidos. Con `RASTRO_DATASETS=off` no hace nada.
"""

from typing import Any

from arq.cron import CronJob, cron

from rastro_api.settings import get_settings

LOCK = "datasets_tick"
EVERY_MINUTES = 5


async def datasets_tick(ctx: dict[str, Any]) -> int:
    """Cuántas actualizaciones encoló (-1: apagado con RASTRO_DATASETS=off)."""
    if not get_settings().datasets_enabled:
        return -1
    return 0


def cron_job() -> CronJob:
    return cron(
        datasets_tick,
        minute=set(range(0, 60, EVERY_MINUTES)),
        second=30,  # lejos del barrido de machines, que va en el segundo 0
        unique=True,
        run_at_startup=False,
    )
