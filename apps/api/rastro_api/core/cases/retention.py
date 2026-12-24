"""Retención de los casos (F8 · D1; F8-02): avisos al dueño y casos vencidos.

- Etapas de aviso: los días de `RASTRO_RETENTION_WARN_DAYS` (por defecto 30 y 7) antes de
  `retention_until` y el día que vence (etapa 0). Cada día cuenta solo la etapa más cercana: un
  caso que entra a 5 días recibe la de 7, no también la de 30.
- Cada aviso se envía una vez por caso, etapa y fecha (`case_retention_notices`, con
  `ON CONFLICT DO NOTHING`: dos barridos a la vez no lo duplican). Prorrogar cambia la fecha, así
  que los avisos de la fecha nueva se vuelven a enviar.
- El aviso va a los dueños del caso (`case_members.role = owner`) en la aplicación
  (`notifications`, kind `retention_warning`) y lleva solo ids, fechas y días: nunca el nombre
  del caso ni valores de entidades.
- Vencido: `retention_until <= hoy`. Se purga a los `RASTRO_RETENTION_GRACE_DAYS` (7) de vencer
  (`purge.py`). Un caso purgado (`purged_at`) ya no avisa ni se purga otra vez.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.audit.log import record
from rastro_api.db.models import Case, CaseMember, CaseRetentionNotice
from rastro_api.db.notification_models import Notification

SYSTEM_ACTOR = "system:retention"
SYSTEM_KIND = "system"
NOTICE_KIND = "retention_warning"


def warn_stage(until: date, today: date, warn_days: Sequence[int]) -> int | None:
    """La etapa de aviso que toca hoy: 0 si ya vence, el menor de `warn_days` que alcanza los días
    que quedan, o `None` si aún falta."""
    left = (until - today).days
    if left <= 0:
        return 0
    reached = [d for d in warn_days if left <= d]
    return min(reached) if reached else None


def purge_on(until: date, grace_days: int) -> date:
    return until + timedelta(days=grace_days)


async def send_warnings(
    db: AsyncSession, today: date, *, warn_days: Sequence[int], grace_days: int = 7
) -> int:
    """Avisa a los dueños de los casos que entran hoy en una etapa. Devuelve cuántos casos avisó.
    Quien llama confirma."""
    horizon = today + timedelta(days=max(warn_days, default=0))
    rows = (
        await db.execute(
            select(Case.id, Case.retention_until)
            .where(Case.purged_at.is_(None), Case.retention_until <= horizon)
            .order_by(Case.retention_until, Case.id)
        )
    ).all()
    warned = 0
    for case_id, until in rows:
        stage = warn_stage(until, today, warn_days)
        if stage is None:
            continue
        new = await db.scalar(
            insert(CaseRetentionNotice)
            .values(case_id=case_id, stage=stage, retention_until=until)
            .on_conflict_do_nothing()
            .returning(CaseRetentionNotice.case_id)
        )
        if new is None:
            continue
        owners = await _owners(db, case_id)
        payload = _payload(case_id, until, today, stage, grace_days)
        for owner in owners:
            db.add(Notification(user_id=owner, kind=NOTICE_KIND, payload=payload))
        record(
            db, actor=SYSTEM_ACTOR, actor_kind=SYSTEM_KIND, action="case.retention_warned",
            case_id=case_id,
            details={"stage": stage, "days_left": payload["days_left"], "owners": len(owners)},
        )  # fmt: skip
        warned += 1
    return warned


def _payload(
    case_id: uuid.UUID, until: date, today: date, stage: int, grace_days: int
) -> dict[str, Any]:
    return {
        "case_id": str(case_id),
        "stage": stage,
        "days_left": max(0, (until - today).days),
        "retention_until": until.isoformat(),
        "purge_on": purge_on(until, grace_days).isoformat(),
    }


async def _owners(db: AsyncSession, case_id: uuid.UUID) -> list[uuid.UUID]:
    return list(
        (
            await db.scalars(
                select(CaseMember.user_id)
                .where(CaseMember.case_id == case_id, CaseMember.role == "owner")
                .order_by(CaseMember.user_id)
            )
        ).all()
    )


@dataclass(frozen=True)
class ExpiredCase:
    case_id: uuid.UUID
    name: str
    status: str
    retention_until: date
    purge_on: date
    due: bool

    def as_dict(self) -> dict[str, Any]:
        return {
            "case_id": str(self.case_id),
            "name": self.name,
            "status": self.status,
            "retention_until": self.retention_until.isoformat(),
            "purge_on": self.purge_on.isoformat(),
            "due": self.due,
        }


async def expired_cases(
    db: AsyncSession, today: date, *, grace_days: int, limit: int = 500
) -> list[ExpiredCase]:
    """Los vencidos sin purgar, el más antiguo primero; `due`: ya pasó la gracia."""
    rows = (
        await db.execute(
            select(Case.id, Case.name, Case.status, Case.retention_until)
            .where(Case.purged_at.is_(None), Case.retention_until <= today)
            .order_by(Case.retention_until, Case.id)
            .limit(limit)
        )
    ).all()
    out = []
    for cid, name, status, until in rows:
        when = purge_on(until, grace_days)
        out.append(ExpiredCase(cid, name, status, until, when, when <= today))
    return out


async def due_case_ids(db: AsyncSession, today: date, *, grace_days: int) -> list[uuid.UUID]:
    """Los que el barrido purga hoy: vencidos hace `grace_days` o más y sin purgar."""
    cutoff = today - timedelta(days=grace_days)
    return list(
        (
            await db.scalars(
                select(Case.id)
                .where(Case.purged_at.is_(None), Case.retention_until <= cutoff)
                .order_by(Case.retention_until, Case.id)
            )
        ).all()
    )
