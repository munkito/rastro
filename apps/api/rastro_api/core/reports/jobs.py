"""Ciclo de vida de un informe (F4b-PLAN §1.2): pedirlo, ver su estado y descargarlo una vez.

Lo compone el worker (`run_report`). Aquí se comprueba el pedido, se guarda la imagen ya limpia
y se encola.
"""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.db.graph_models import Entity
from rastro_api.db.models import Graph, User
from rastro_api.db.report_models import ReportJob
from rastro_sdk.reports import MAX_REPORT_ENTITIES as _MAX

MAX_REPORT_ENTITIES = _MAX  # decisión del usuario (19/12/2026); con más, una selección o CSV
# Presupuesto de bytes de lo que carga un informe (JSON estimado: entidades, enlaces, procedencia).
# El worker tiene 1 GB y el dato vive varias veces (filas, diccionarios, copia serializada): igual
# que la exportación (48 MiB para 512 MiB), se queda en una fracción pequeña. Hallazgo F7.
MAX_REPORT_BYTES = 64 * 1024 * 1024
ACTIVE = ("queued", "running")
KEEP_FOR = timedelta(hours=24)
JOB_FUNCTION = "run_report"


class ReportRejected(Exception):
    def __init__(self, status: int, code: str, info: Any = None) -> None:
        super().__init__(code)
        self.status, self.code, self.info = status, code, info


def job_out(job: ReportJob) -> dict[str, Any]:
    return {
        "id": str(job.id),
        "graph_id": str(job.graph_id),
        "format": job.format_id,
        "scope": job.scope,
        "lang": job.lang,
        "classification": job.classification,
        "status": job.status,
        "progress": job.progress,
        "entities": job.entities,
        "error": job.error,
        "size": job.size,
        "available": job.__dict__.get("has_file", False),  # recién creado: aún sin fichero
        "created_at": job.created_at.isoformat() if job.created_at else None,
    }


async def purge_stale(db: AsyncSession) -> None:
    """Pasadas 24 h, el fichero y la imagen se borran y lo que seguía en marcha pasa a error."""
    limit = datetime.now(UTC) - KEEP_FOR
    await db.execute(
        update(ReportJob)
        .where(ReportJob.status.in_(ACTIVE), ReportJob.created_at < limit)
        .values(status="error", error="Caducado", image=None, finished_at=datetime.now(UTC))
    )
    await db.execute(
        update(ReportJob)
        .where(ReportJob.created_at < limit, ReportJob.file.is_not(None))
        .values(file=None, image=None)
    )


async def count_entities(db: AsyncSession, graph_id: uuid.UUID, ids: list[str] | None) -> int:
    q = select(func.count()).select_from(Entity).where(Entity.graph_id == graph_id)
    if ids is not None:
        q = q.where(Entity.id.in_([uuid.UUID(i) for i in ids]))
    return int(await db.scalar(q) or 0)


def parse_ids(ids: list[str]) -> list[str]:
    out: list[str] = []
    for raw in ids:
        try:
            out.append(str(uuid.UUID(raw)))
        except (ValueError, TypeError, AttributeError):
            raise ReportRejected(422, "unknown_entities") from None
    return sorted(set(out))


async def ensure_idle(db: AsyncSession, user: User) -> None:
    """Rechaza ya (409) si el usuario tiene un informe en marcha: sin gastar CPU en su imagen.

    `create` lo vuelve a comprobar con el bloqueo del usuario; esta es la comprobación barata."""
    busy = await db.scalar(
        select(ReportJob.id).where(ReportJob.user_id == user.id, ReportJob.status.in_(ACTIVE))
    )
    if busy is not None:
        raise ReportRejected(409, "report_running", str(busy))


async def create(
    db: AsyncSession,
    *,
    user: User,
    graph: Graph,
    format_id: str,
    scope: str,
    entity_ids: list[str] | None,
    lang: str,
    classification: str,
    image: bytes | None,
) -> ReportJob:
    await purge_stale(db)
    ids: list[str] | None = None
    if scope == "selection":
        if not entity_ids:
            raise ReportRejected(422, "empty_selection")
        if len(entity_ids) > MAX_REPORT_ENTITIES:
            raise ReportRejected(
                422, "too_many_entities", {"entities": len(entity_ids), "max": MAX_REPORT_ENTITIES}
            )
        ids = parse_ids(entity_ids)
        if await count_entities(db, graph.id, ids) != len(ids):
            raise ReportRejected(422, "unknown_entities")
        n = len(ids)
    else:
        n = await count_entities(db, graph.id, None)
    if n > MAX_REPORT_ENTITIES:
        raise ReportRejected(422, "too_many_entities", {"entities": n, "max": MAX_REPORT_ENTITIES})
    # el bloqueo del usuario ordena dos pedidos a la vez: solo uno ve que no hay otro en marcha
    await db.scalar(select(User.id).where(User.id == user.id).with_for_update())
    busy = await db.scalar(
        select(ReportJob.id).where(ReportJob.user_id == user.id, ReportJob.status.in_(ACTIVE))
    )
    if busy is not None:
        raise ReportRejected(409, "report_running", str(busy))
    job = ReportJob(
        id=uuid.uuid4(),
        graph_id=graph.id,
        user_id=user.id,
        username=user.username,
        format_id=format_id,
        scope=scope,
        entity_ids=ids,
        lang=lang,
        classification=classification,
        image=image,
        status="queued",
        progress=0,
        entities=n,
        info={},
    )
    db.add(job)
    return job
