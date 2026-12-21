"""Al arrancar el worker, lo que quedó «en curso» es de un proceso que ya no existe (F-5).

Si el worker murió a mitad (o arq lo mató por tiempo), el informe o la importación seguían
«en curso» hasta caducar a las 24 h y bloqueaban al usuario (`report_running`, `import_running`).
Se da por hecho un único worker por despliegue (así va `docker-compose.yml`).
"""

from datetime import UTC, datetime

from redis.asyncio import Redis
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.db.base import get_engine
from rastro_api.db.import_models import ImportJob
from rastro_api.db.report_models import ReportJob
from rastro_api.db.transform_models import TransformJob
from rastro_api.logging_setup import log
from rastro_worker.execute import finish
from rastro_worker.imports import INTERRUPTED


async def fail_running_jobs() -> int:
    """Pasa a error los informes y las importaciones en curso. Devuelve cuántos eran."""
    now = datetime.now(UTC)
    async with AsyncSession(get_engine()) as db:
        reports = await db.execute(
            update(ReportJob)
            .where(ReportJob.status == "running")
            .values(status="error", error=INTERRUPTED, image=None, finished_at=now)
        )
        imports = await db.execute(
            update(ImportJob)
            .where(ImportJob.status == "running")
            .values(status="error", error=INTERRUPTED, data=None, finished_at=now)
        )
        await db.commit()
    n = int(reports.rowcount or 0) + int(imports.rowcount or 0)  # type: ignore[attr-defined]
    if n:
        log.warning("worker.interrupted_jobs_failed", count=n)
    return n


async def fail_running_transform_jobs(redis: Redis) -> int:
    """Pasa a error los jobs de transform «en curso» (F5-14): cierran su ejecución, y si era de
    una machine, `finish` encola su avance. Si no, la machine esperaría para siempre a un hijo
    huérfano. Devuelve cuántos eran."""
    async with AsyncSession(get_engine()) as db:
        rows = (
            await db.execute(
                select(TransformJob.id, TransformJob.run_id).where(TransformJob.status == "running")
            )
        ).all()
    for job_id, run_id in rows:
        async with AsyncSession(get_engine(), expire_on_commit=False) as db:
            await finish(db, redis, run_id, job_id, "error", INTERRUPTED)
    if rows:
        log.warning("worker.interrupted_transform_jobs_failed", count=len(rows))
    return len(rows)
