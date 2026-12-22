"""Job `refresh_dataset` (F6b-1 D2, ADR 0015): descarga, analiza en un proceso hijo y carga una
generación nueva de un conjunto de datos.

Reservado por E1a: registrado en `WorkerSettings` y sin trabajo todavía. E1b lo completa
(`core/datasets/fetch.py`, `child.py` y `load.py`) y añade la recuperación al arrancar de los
conjuntos que quedaron «en curso».
"""

from typing import Any

JOB_NAME = "refresh_dataset"


async def refresh_dataset(ctx: dict[str, Any], dataset_id: str, *, manual: bool = False) -> str:
    """Resultado de la actualización: `ok`, `unchanged`, `failed`, `skipped`… (E1b)."""
    return "skipped"
