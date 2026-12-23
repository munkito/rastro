"""Borrado de los ficheros de los conjuntos en modo `file` que llevan `files.EXPIRE_AFTER` sin
una comprobación correcta (F6b-3 D3, ADR 0017; EULA de GeoLite2: no se usan datos de más de 30
días). Lo llama el barrido del worker. El conjunto queda «sin datos» con el motivo, y se audita
como `dataset.expired`; la siguiente actualización correcta lo repone."""

import asyncio
from datetime import datetime
from pathlib import Path

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from rastro_api.core.audit.log import record
from rastro_api.core.datasets import files
from rastro_api.core.datasets.registry import DatasetRegistry
from rastro_api.db.dataset_models import Dataset
from rastro_api.logging_setup import log

EXPIRED = "datos borrados: 30 días sin poder comprobar la versión (condiciones del proveedor)"


async def expire_files(
    engine: AsyncEngine, registry: DatasetRegistry, root: Path, now: datetime
) -> list[str]:
    """Borra los ficheros caducados; devuelve los conjuntos afectados."""
    ids = [e.id for e in registry if e.spec.mode == "file"]
    if not ids:
        return []
    async with AsyncSession(engine) as db:
        rows = (await db.scalars(select(Dataset).where(Dataset.id.in_(ids)))).all()
        stale = [
            r.id
            for r in rows
            if r.generation_at is not None
            and r.status != "running"
            and files.expired(r.last_success_at or r.generation_at, now)
        ]
        for dataset_id in stale:
            await db.execute(
                update(Dataset)
                .where(Dataset.id == dataset_id)
                .values(
                    generation_at=None,
                    records=0,
                    etag=None,
                    last_modified=None,
                    last_error=EXPIRED,
                    last_error_at=now,
                )
            )
            record(
                db, actor="system", actor_kind="system", action="dataset.expired",
                target=dataset_id, details={"after_days": files.EXPIRE_AFTER.days},
            )  # fmt: skip
        await db.commit()
    for dataset_id in stale:  # después del commit: un lector ya no ve la generación
        await asyncio.to_thread(files.remove_except, root, dataset_id, None)
        log.warning("dataset.expired", dataset=dataset_id)
    return stale
