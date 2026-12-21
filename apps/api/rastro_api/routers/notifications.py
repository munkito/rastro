"""Avisos en la aplicación (F5-20; docs/api/F5.md §6.1). Cada usuario solo ve y marca los suyos;
uno ajeno responde 404, como uno que no existe."""

import uuid
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query, Response
from sqlalchemy import func, select, tuple_, update

from rastro_api.core.auth.deps import DB, CurrentUser
from rastro_api.core.cases.access import parse_id
from rastro_api.db.notification_models import Notification

router = APIRouter(tags=["notifications"])


def _out(n: Notification) -> dict[str, Any]:
    return {
        "id": str(n.id),
        "kind": n.kind,
        "payload": n.payload,
        "created_at": n.created_at.isoformat(),
        "read_at": n.read_at.isoformat() if n.read_at else None,
    }


@router.get("/api/notifications")
async def list_notifications(
    user: CurrentUser,
    db: DB,
    unread: bool = False,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    before: Annotated[str | None, Query(max_length=64)] = None,
) -> dict[str, Any]:
    stmt = select(Notification).where(Notification.user_id == user.id)
    if unread:
        stmt = stmt.where(Notification.read_at.is_(None))
    if before is not None:
        try:
            ref = await db.get(Notification, uuid.UUID(before))
        except ValueError:
            ref = None
        if ref is None or ref.user_id != user.id:
            raise HTTPException(422, "invalid_before")
        key = tuple_(Notification.created_at, Notification.id)
        stmt = stmt.where(key < tuple_(ref.created_at, ref.id))
    rows = await db.scalars(
        stmt.order_by(Notification.created_at.desc(), Notification.id.desc()).limit(limit)
    )
    count = await db.scalar(
        select(func.count())
        .select_from(Notification)
        .where(Notification.user_id == user.id, Notification.read_at.is_(None))
    )
    return {"items": [_out(n) for n in rows.all()], "unread": int(count or 0)}


@router.post("/api/notifications/read-all", status_code=204)
async def read_all(user: CurrentUser, db: DB) -> Response:
    await db.execute(
        update(Notification)
        .where(Notification.user_id == user.id, Notification.read_at.is_(None))
        .values(read_at=datetime.now(UTC))
    )
    await db.commit()
    return Response(status_code=204)


@router.post("/api/notifications/{notification_id}/read", status_code=204)
async def read_one(notification_id: str, user: CurrentUser, db: DB) -> Response:
    n = await db.get(Notification, parse_id(notification_id))
    if n is None or n.user_id != user.id:
        raise HTTPException(404, "not_found")
    if n.read_at is None:
        n.read_at = datetime.now(UTC)
        await db.commit()
    return Response(status_code=204)
