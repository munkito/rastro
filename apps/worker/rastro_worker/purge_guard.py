"""Lo que un job de transform escribe al terminar, frente a una purga del caso (F8-03).

La purga bloquea el caso (`FOR UPDATE`) y, con él bloqueado, borra la caché del caso y tacha los
errores de sus jobs. Leer `purged_at` con `FOR SHARE` ordena el job con ella: o la purga ya se
confirmó (y se ve aquí), o espera a que el job confirme y luego se lleva lo que escribió.
Pistas del escaneo de F8: un job sin resultados no pasa por `submit_ops` (que lo comprueba) y su
caché quedaba tras la purga; un error escrito después del tachado conservaba el valor consultado.
"""

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.db.models import Case
from rastro_api.db.transform_models import TransformRun

REDACTED = "[redacted]"  # lo mismo que pone `purge_extra`


async def case_purged(db: AsyncSession, case_id: uuid.UUID) -> bool:
    stmt = select(Case.purged_at).where(Case.id == case_id).with_for_update(read=True)
    return (await db.scalar(stmt)) is not None


async def scrub_error(
    db: AsyncSession, run_id: uuid.UUID, error: str | None, error_code: str | None
) -> str | None:
    """El error tal cual, o `[redacted]` si el caso de la ejecución ya está purgado (el código se
    conserva, como en la purga). El aviso propio de la purga no lleva datos y se deja."""
    if not error or error_code == "case_purged":
        return error
    case_id = await db.scalar(select(TransformRun.case_id).where(TransformRun.id == run_id))
    if case_id is not None and await case_purged(db, case_id):
        return REDACTED
    return error
