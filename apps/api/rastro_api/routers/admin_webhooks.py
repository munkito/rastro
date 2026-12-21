"""Webhooks de aviso (F5-20; docs/api/F5.md §6.2). Los administra un `admin`.

El secreto lo genera el servidor y solo sale en la respuesta de crear o rotar: nunca en las
demás respuestas, la auditoría ni los registros. La auditoría guarda el host, no la URL entera
(puede llevar un token en la consulta). Cualquier usuario puede listarlos (id, nombre y si está
activo) para elegir uno en una programación (`GET /api/webhooks`).
"""

import uuid
from datetime import UTC, datetime
from typing import Annotated, Any

import httpx
from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from rastro_api.core.audit.log import record
from rastro_api.core.auth.deps import DB, CurrentUser, require_roles
from rastro_api.core.cases.access import parse_id
from rastro_api.core.machines import notify, webhooks
from rastro_api.db.models import User
from rastro_api.db.notification_models import NotificationWebhook
from rastro_api.routers.common import master_key
from rastro_api.settings import get_settings

router = APIRouter(tags=["admin"])
Admin = Annotated[User, Depends(require_roles("admin"))]
BASE = "/api/admin/webhooks"

Name = Annotated[str, Field(min_length=1, max_length=64)]
Url = Annotated[str, Field(min_length=1, max_length=2048)]


def _url(v: str | None) -> str | None:
    if v is None:
        return None
    try:
        return webhooks.check_url(v)
    except ValueError:
        raise ValueError("invalid_url") from None


def _name(v: str | None) -> str | None:
    if v is None:
        return None
    v = v.strip()
    if not v or any(ord(c) < 32 or ord(c) == 127 for c in v):
        raise ValueError("invalid_name")
    return v


class WebhookIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Name
    url: Url

    _n = field_validator("name")(_name)
    _u = field_validator("url")(_url)


class WebhookPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Name | None = None
    url: Url | None = None
    enabled: bool | None = None

    _n = field_validator("name")(_name)
    _u = field_validator("url")(_url)


def _out(w: NotificationWebhook) -> dict[str, Any]:
    return {
        "id": str(w.id),
        "name": w.name,
        "url": w.url,
        "enabled": w.enabled,
        "last_status": w.last_status,
        "last_error": w.last_error,
        "last_at": w.last_at.isoformat() if w.last_at else None,
        "created_at": w.created_at.isoformat() if w.created_at else None,
    }


def _host(url: str) -> str:
    return httpx.URL(url).host


def _audit(user: User, action: str, w: NotificationWebhook, **extra: Any) -> dict[str, Any]:
    details = {"webhook_id": str(w.id), "name": w.name, "host": _host(w.url), **extra}
    return {"actor": user.username, "action": action, "target": w.name, "details": details}


async def _get(db: DB, webhook_id: str) -> NotificationWebhook:
    w = await db.get(NotificationWebhook, parse_id(webhook_id))
    if w is None:
        raise HTTPException(404, "not_found")
    return w


async def _taken(db: DB, name: str, other: uuid.UUID | None = None) -> bool:
    found = await db.scalar(select(NotificationWebhook.id).where(NotificationWebhook.name == name))
    return found is not None and found != other


def _name_taken() -> JSONResponse:
    return JSONResponse({"detail": "name_taken", "info": ""}, status_code=409)


@router.get("/api/webhooks")
async def choices(user: CurrentUser, db: DB) -> list[dict[str, Any]]:
    """Para elegir uno en una programación: sin URL ni secreto."""
    rows = await db.scalars(select(NotificationWebhook).order_by(NotificationWebhook.name))
    return [{"id": str(w.id), "name": w.name, "enabled": w.enabled} for w in rows.all()]


@router.get(BASE)
async def list_webhooks(user: Admin, db: DB) -> list[dict[str, Any]]:
    rows = await db.scalars(select(NotificationWebhook).order_by(NotificationWebhook.name))
    return [_out(w) for w in rows.all()]


@router.post(BASE, status_code=201)
async def create_webhook(body: WebhookIn, user: Admin, db: DB) -> Any:
    if await _taken(db, body.name):
        return _name_taken()
    secret = webhooks.new_secret()
    w = NotificationWebhook(id=uuid.uuid4(), name=body.name, url=body.url, created_by=user.id)
    webhooks.set_secret(master_key(), w, secret)
    db.add(w)
    record(db, **_audit(user, "webhook.created", w))
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        return _name_taken()
    await db.refresh(w)
    return JSONResponse({**_out(w), "secret": secret}, status_code=201)


@router.patch(f"{BASE}/{{webhook_id}}")
async def update_webhook(webhook_id: str, body: WebhookPatch, user: Admin, db: DB) -> Any:
    w = await _get(db, webhook_id)
    if body.name is not None and await _taken(db, body.name, w.id):
        return _name_taken()
    changed = sorted(k for k in body.model_fields_set if getattr(body, k) is not None)
    if body.name is not None:
        w.name = body.name
    if body.url is not None:
        w.url = body.url
    if body.enabled is not None:
        w.enabled = body.enabled
    record(db, **_audit(user, "webhook.updated", w, changed=changed))
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        return _name_taken()
    return _out(w)


@router.post(f"{BASE}/{{webhook_id}}/rotate")
async def rotate_webhook(webhook_id: str, user: Admin, db: DB) -> dict[str, str]:
    w = await _get(db, webhook_id)
    secret = webhooks.new_secret()
    webhooks.set_secret(master_key(), w, secret)
    record(db, **_audit(user, "webhook.rotated", w))
    await db.commit()
    return {"secret": secret}


@router.post(f"{BASE}/{{webhook_id}}/test")
async def test_webhook(webhook_id: str, user: Admin, db: DB) -> dict[str, Any]:
    """Envía un evento `test` ahora, sin reintentos, y guarda el resultado en la fila."""
    w = await _get(db, webhook_id)
    now = datetime.now(UTC)
    body = notify.body("test", now, webhook_id=str(w.id))
    result = await webhooks.post(
        w.url, webhooks.get_secret(master_key(), w), "test", body.encode(),
        allow=tuple(get_settings().egress_allow), timestamp=int(now.timestamp()),
    )  # fmt: skip
    webhooks.record_result(w, result, now)
    record(db, **_audit(user, "webhook.tested", w, ok=result.ok, status=result.status))
    await db.commit()
    return {"ok": result.ok, "status": result.status, "error": result.error}


@router.delete(f"{BASE}/{{webhook_id}}", status_code=204)
async def delete_webhook(webhook_id: str, user: Admin, db: DB) -> Response:
    w = await _get(db, webhook_id)
    record(db, **_audit(user, "webhook.deleted", w))
    await db.delete(w)  # las programaciones que lo usaban se quedan sin webhook (SET NULL)
    await db.commit()
    return Response(status_code=204)
