"""Barrido diario de la retención (F8 · D1; F8-02 y F8-03): cron de arq a las 03:40 UTC.

Con un cerrojo consultivo (`pg_try_advisory_lock`), envía los avisos que tocan hoy, borra la
caché de transforms caducada (también la anterior a 0019, sin caso) y purga los
casos vencidos hace `RASTRO_RETENTION_GRACE_DAYS` días o más (`core/cases/purge.py`), uno por
transacción y con un presupuesto de tiempo cada uno (`CASE_BUDGET_S`): un caso que falla o no cabe
en su presupuesto se deshace y no para a los demás; se reintenta al día siguiente. Repetirlo el
mismo día no hace nada nuevo (avisos una vez por etapa; un caso purgado ya no cuenta).
"""

import asyncio
from datetime import UTC, date, datetime
from typing import Any

from arq.cron import CronJob, cron
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.cases import retention
from rastro_api.core.cases.purge import PurgeRefused, purge_case
from rastro_api.core.catalog.generation import CatalogChanged
from rastro_api.core.packages.runtime import refresh_ctx
from rastro_api.core.transforms.cache import purge_expired
from rastro_api.db.base import get_engine
from rastro_api.logging_setup import log
from rastro_api.settings import get_settings

LOCK = "retention_tick"
# Tiempo máximo de la purga de un caso. El job entero de arq tiene 15 min: un caso enorme no debe
# agotarlo y dejar sin purgar a los que vienen detrás (F8, escaneo F13).
CASE_BUDGET_S = 300.0


async def _purge_one(ctx: dict[str, Any], case_id: Any, today: date, grace: int) -> bool:
    for attempt in range(2):
        async with AsyncSession(get_engine(), expire_on_commit=False) as db:
            try:
                counts = await purge_case(
                    db, case_id, catalog=ctx["catalog"], today=today, grace_days=grace
                )
                await db.commit()
            except CatalogChanged:
                await db.rollback()
                if attempt:
                    raise
                await refresh_ctx(ctx, force=True)
                continue
            except PurgeRefused:  # prorrogado o purgado entre la consulta y el bloqueo
                await db.rollback()
                return False
        log.info("retention.purged", case_id=str(case_id), **counts)
        return True
    return False


async def run(ctx: dict[str, Any], *, today: date | None = None) -> dict[str, int]:
    """Avisos y purgas de `today` (por defecto, hoy en UTC). Sin cerrojo: lo pone `tick`."""
    settings = get_settings()
    today = today or datetime.now(UTC).date()
    grace = settings.retention_grace_days
    async with AsyncSession(get_engine()) as db:
        warned = await retention.send_warnings(
            db, today, warn_days=settings.retention_warn_days, grace_days=grace
        )
        # la caché caducada ya no se sirve, pero guarda resultados: se borra (pista 23)
        expired = await purge_expired(db)
        await db.commit()
        due = await retention.due_case_ids(db, today, grace_days=grace)
    if expired:
        log.info("retention.cache_expired_deleted", count=expired)
    purged = failed = 0
    for case_id in due:
        try:
            purged += await asyncio.wait_for(
                _purge_one(ctx, case_id, today, grace), timeout=CASE_BUDGET_S
            )
        except TimeoutError:  # la transacción se deshace; el caso se reintenta mañana
            failed += 1
            log.error("retention.purge_failed", case_id=str(case_id), error="TimeoutError")
        except Exception as exc:  # se registra el tipo, nunca valores
            failed += 1
            log.error("retention.purge_failed", case_id=str(case_id), error=type(exc).__name__)
    return {"warned": warned, "purged": purged, "failed": failed}


async def retention_tick(ctx: dict[str, Any]) -> dict[str, int] | None:
    """`None` si otro barrido tiene el cerrojo."""
    async with get_engine().connect() as conn:
        key = {"k": LOCK}
        got = await conn.scalar(text("SELECT pg_try_advisory_lock(hashtextextended(:k, 0))"), key)
        await conn.commit()
        if not got:
            return None
        try:
            await refresh_ctx(ctx)
            return await run(ctx)
        finally:
            await conn.execute(text("SELECT pg_advisory_unlock(hashtextextended(:k, 0))"), key)
            await conn.commit()


def cron_job() -> CronJob:
    return cron(retention_tick, hour=3, minute=40, second=15, unique=True, run_at_startup=False)
