"""Lectura del registro de auditoría. No hay rutas de escritura."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select

from rastro_api.core.auth.deps import DB, require_roles
from rastro_api.core.cases.access import parse_id
from rastro_api.db.models import AuditEntry, User
from rastro_api.schemas import AuditOut

router = APIRouter(prefix="/api/audit", tags=["audit"])
Reader = Annotated[User, Depends(require_roles("admin", "auditor"))]


@router.get("", response_model=list[AuditOut])
async def list_audit(
    _: Reader,
    db: DB,
    case_id: str | None = None,
    actor: str | None = Query(default=None, max_length=64),
    action: str | None = Query(default=None, max_length=64),
    limit: int = Query(default=100, ge=1, le=500),
    before_id: int | None = Query(default=None, ge=1, le=2**63 - 1),
) -> list[AuditEntry]:
    stmt = select(AuditEntry)
    if case_id:
        stmt = stmt.where(AuditEntry.case_id == parse_id(case_id))
    if actor:
        stmt = stmt.where(AuditEntry.actor == actor)
    if action:
        stmt = stmt.where(AuditEntry.action == action)
    if before_id:
        stmt = stmt.where(AuditEntry.id < before_id)
    return list((await db.scalars(stmt.order_by(AuditEntry.id.desc()).limit(limit))).all())
