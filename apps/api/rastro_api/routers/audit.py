"""Lectura y exportación del registro de auditoría. No hay rutas de escritura."""

import csv
import io
import json
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Annotated, Any, Literal, TypeVar

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import Select, select

from rastro_api.core.audit.log import record
from rastro_api.core.auth.deps import DB, require_roles
from rastro_api.core.cases.access import parse_id
from rastro_api.db.models import AuditEntry, User
from rastro_api.schemas import AuditOut

S = TypeVar("S", bound=Select[Any])

router = APIRouter(prefix="/api/audit", tags=["audit"])
Reader = Annotated[User, Depends(require_roles("admin", "auditor"))]

EXPORT_MAX_ROWS = 100_000
"""Tope de filas de una exportación (F8-04); más, con filtros o varias descargas con `before_id`."""
_BATCH = 1_000
_COLUMNS = ("id", "at", "actor", "actor_kind", "action", "case_id", "target", "details")
_FORMULA = ("=", "+", "-", "@", "\t", "\r")


class Filters:
    """Los filtros comunes de la lista y de la exportación."""

    def __init__(
        self,
        case_id: str | None = None,
        actor: str | None = Query(default=None, max_length=64),
        action: str | None = Query(default=None, max_length=64),
        actor_kind: Literal["user", "agent", "system"] | None = None,
        token_id: uuid.UUID | None = None,
        before_id: int | None = Query(default=None, ge=1, le=2**63 - 1),
    ) -> None:
        if any("\0" in (v or "") for v in (case_id, actor, action)):
            # Postgres no admite NUL en texto: sin esto, el filtro daba 500 (pruebas a ciegas F8)
            raise HTTPException(422, "invalid_filter")
        self.case_id, self.actor, self.action = case_id, actor, action
        self.actor_kind, self.token_id, self.before_id = actor_kind, token_id, before_id

    def apply(self, stmt: S) -> S:
        if self.case_id:
            stmt = stmt.where(AuditEntry.case_id == parse_id(self.case_id))
        if self.actor:
            stmt = stmt.where(AuditEntry.actor == self.actor)
        if self.action:
            stmt = stmt.where(AuditEntry.action == self.action)
        if self.actor_kind:
            stmt = stmt.where(AuditEntry.actor_kind == self.actor_kind)
        if self.token_id:
            # entradas del agente con ese token personal (F7, docs/api/F7.md §4)
            stmt = stmt.where(AuditEntry.details["agent"]["token_id"].astext == str(self.token_id))
        if self.before_id:
            stmt = stmt.where(AuditEntry.id < self.before_id)
        return stmt

    def as_details(self) -> dict[str, Any]:
        raw = {
            "case_id": self.case_id,
            "actor": self.actor,
            "action": self.action,
            "actor_kind": self.actor_kind,
            "token_id": str(self.token_id) if self.token_id else None,
            "before_id": self.before_id,
        }
        return {k: v for k, v in raw.items() if v is not None}


@router.get("", response_model=list[AuditOut])
async def list_audit(
    _: Reader,
    db: DB,
    f: Annotated[Filters, Depends()],
    limit: int = Query(default=100, ge=1, le=500),
) -> list[AuditEntry]:
    stmt = f.apply(select(AuditEntry)).order_by(AuditEntry.id.desc()).limit(limit)
    return list((await db.scalars(stmt)).all())


def _row(e: AuditEntry) -> dict[str, Any]:
    return AuditOut.model_validate(e).model_dump(mode="json")


def _cell(v: Any) -> str:
    text = v if isinstance(v, str) else json.dumps(v, ensure_ascii=False) if v is not None else ""
    # una celda que empieza por = + - @ es una fórmula en una hoja: se neutraliza con un apóstrofo
    return "'" + text if text.startswith(_FORMULA) else text


def _csv_line(values: list[str]) -> str:
    buf = io.StringIO()
    csv.writer(buf, lineterminator="\r\n").writerow(values)
    return buf.getvalue()


@router.get("/export")
async def export_audit(
    user: Reader,
    db: DB,
    f: Annotated[Filters, Depends()],
    format: Literal["csv", "jsonl"] = "csv",
    limit: int = Query(default=EXPORT_MAX_ROWS, ge=1, le=EXPORT_MAX_ROWS),
) -> StreamingResponse:
    """Descarga en CSV o JSON Lines, de la más reciente a la más antigua, por lotes (F8-04)."""
    base = f.apply(select(AuditEntry)).order_by(AuditEntry.id.desc())
    # se lee por lotes de 1.000 antes de responder, para auditar cuántas filas salen
    rows: list[dict[str, Any]] = []
    cursor: int | None = None
    while len(rows) < limit:
        stmt = base if cursor is None else base.where(AuditEntry.id < cursor)
        batch = list((await db.scalars(stmt.limit(min(_BATCH, limit - len(rows))))).all())
        if not batch:
            break
        rows.extend(_row(e) for e in batch)
        cursor = batch[-1].id
    record(
        db,
        actor=user.username,
        action="audit.exported",
        details={"format": format, "filters": f.as_details(), "rows": len(rows)},
    )
    await db.commit()

    async def body() -> AsyncIterator[str]:
        if format == "csv":
            yield _csv_line(list(_COLUMNS))
            for r in rows:
                yield _csv_line([_cell(r[c]) for c in _COLUMNS])
        else:
            for r in rows:
                yield json.dumps(r, ensure_ascii=False) + "\n"

    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    media = "text/csv; charset=utf-8" if format == "csv" else "application/x-ndjson"
    return StreamingResponse(
        body(),
        media_type=media,
        headers={"Content-Disposition": f'attachment; filename="auditoria-{stamp}.{format}"'},
    )
