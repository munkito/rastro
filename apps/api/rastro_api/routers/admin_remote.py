"""Administración de servidores de transforms remotos (F6 · E3, docs/api/F6.md).

Solo `admin`. El token se guarda cifrado y nunca vuelve a salir: ni en las respuestas (solo
`has_token`), ni en la auditoría, ni en los errores de validación.
"""

import re
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import select

from rastro_api.core.audit.log import record
from rastro_api.core.auth.deps import DB, require_roles
from rastro_api.core.transforms.remote_manifest import (
    SERVER_NAME_PATTERN,
    ManifestError,
    warnings_text,
)
from rastro_api.core.transforms.remote_servers import normalize_url, probe, read_manifest
from rastro_api.core.transforms.remote_tokens import decrypt_token, set_token
from rastro_api.core.transforms.trx_probe import probe_trx
from rastro_api.db.models import User
from rastro_api.db.remote_models import RemoteServer
from rastro_api.routers.common import master_key
from rastro_api.settings import get_settings

router = APIRouter(tags=["admin"])
Admin = Annotated[User, Depends(require_roles("admin"))]

MIN_TOKEN, MAX_TOKEN = 16, 4096
TRX_NO_MANIFEST = (
    "un servidor TRX no tiene listado de transforms: se escriben a mano con "
    "PUT /api/admin/remote-servers/{id}/transforms"
)
_TOKEN_OK = re.compile(r"^[\x21-\x7e]+$")  # ASCII visible: va en una cabecera HTTP


def egress_allow() -> Sequence[str]:
    """Redes internas permitidas (`RASTRO_EGRESS_ALLOW`), como en el worker."""
    return tuple(get_settings().egress_allow)


def _check_token(v: str) -> str:
    if not _TOKEN_OK.match(v):
        raise ValueError("token_characters")
    return v


Token = Annotated[str, Field(min_length=MIN_TOKEN, max_length=MAX_TOKEN)]
Url = Annotated[str, Field(min_length=1, max_length=2048)]


class ServerIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Annotated[str, Field(pattern=SERVER_NAME_PATTERN)]
    kind: Literal["rastro", "trx"] = "rastro"
    url: Url
    token: Token | None = None  # obligatorio en `rastro`; opcional en `trx` (F6 · E4)

    @field_validator("url")
    @classmethod
    def _u(cls, v: str) -> str:
        return normalize_url(v)

    @field_validator("token")
    @classmethod
    def _t(cls, v: str | None) -> str | None:
        return None if v is None else _check_token(v)

    @model_validator(mode="after")
    def _token_required(self) -> "ServerIn":
        if self.kind == "rastro" and self.token is None:
            raise ValueError("token_required")
        return self


class ServerPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    url: Url | None = None
    token: Token | None = None
    enabled: bool | None = None

    @field_validator("url")
    @classmethod
    def _u(cls, v: str | None) -> str | None:
        return None if v is None else normalize_url(v)

    @field_validator("token")
    @classmethod
    def _t(cls, v: str | None) -> str | None:
        return None if v is None else _check_token(v)


def server_out(row: RemoteServer) -> dict[str, Any]:
    manifest = row.manifest or {}
    return {
        "id": str(row.id),
        "name": row.name,
        "kind": row.kind,
        "url": row.url,
        "enabled": row.enabled,
        "has_token": bool(row.token_enc),
        "manifest": manifest or None,
        "transforms": [t["id"] for t in manifest.get("transforms", [])],
        "manifest_read_at": row.manifest_read_at.isoformat() if row.manifest_read_at else None,
        "manifest_error": row.manifest_error,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "package": row.package_id,  # paquete instalado que lo declaró (F6 · E5)
    }


async def load_server(db: DB, server_id: str) -> RemoteServer:
    try:
        sid = uuid.UUID(server_id)
    except ValueError:
        raise HTTPException(404, "not_found") from None
    row = await db.get(RemoteServer, sid)
    if row is None:
        raise HTTPException(404, "not_found")
    return row


@router.get("/api/admin/remote-servers")
async def list_servers(_: Admin, db: DB) -> list[dict[str, Any]]:
    rows = (await db.scalars(select(RemoteServer).order_by(RemoteServer.name))).all()
    return [server_out(r) for r in rows]


@router.post("/api/admin/remote-servers", status_code=201)
async def create_server(body: ServerIn, admin: Admin, db: DB) -> Any:
    if await db.scalar(select(RemoteServer.id).where(RemoteServer.name == body.name)):
        return JSONResponse({"detail": "name_taken"}, status_code=409)
    row = RemoteServer(
        id=uuid.uuid4(), name=body.name, kind=body.kind, url=body.url, enabled=True,
        created_by=admin.id,
    )  # fmt: skip
    if body.token is not None:
        set_token(master_key(), row, body.token)
    else:
        row.token_enc = ""  # servidor TRX sin token: no se manda `Authorization`
    db.add(row)
    record(
        db,
        actor=admin.username,
        action="remote_server.created",
        target=body.name,
        details={"id": str(row.id), "kind": body.kind, "url": body.url},
    )
    await db.commit()
    await db.refresh(row)
    return server_out(row)


@router.patch("/api/admin/remote-servers/{server_id}")
async def update_server(server_id: str, body: ServerPatch, admin: Admin, db: DB) -> Any:
    row = await load_server(db, server_id)
    changes: dict[str, Any] = {}
    if body.url is not None and body.url != row.url:
        row.url = changes["url"] = body.url
        if row.token_enc and body.token is None:
            # El token se guardó para el host anterior: no se reenvía a otro (F43). Hay que
            # escribir uno nuevo en la misma petición o después.
            row.token_enc = ""
            changes["token_cleared"] = True
    if body.token is not None:
        set_token(master_key(), row, body.token)
        changes["token_changed"] = True  # nunca el valor
    if body.enabled is not None and body.enabled != row.enabled:
        row.enabled = changes["enabled"] = body.enabled
    record(
        db,
        actor=admin.username,
        action="remote_server.updated",
        target=row.name,
        details={"id": str(row.id), **changes},
    )
    await db.commit()
    return server_out(row)


@router.delete("/api/admin/remote-servers/{server_id}", status_code=204)
async def delete_server(server_id: str, admin: Admin, db: DB) -> None:
    row = await load_server(db, server_id)
    await db.delete(row)
    record(
        db,
        actor=admin.username,
        action="remote_server.deleted",
        target=row.name,
        details={"id": str(row.id)},
    )
    await db.commit()


@router.post("/api/admin/remote-servers/{server_id}/manifest")
async def refresh_manifest(server_id: str, request: Request, admin: Admin, db: DB) -> Any:
    """Lee `GET /manifest` y guarda la parte aceptada. Si falla, se conserva el anterior."""
    row = await load_server(db, server_id)
    if row.kind == "trx":
        return JSONResponse({"detail": "trx_no_manifest", "info": TRX_NO_MANIFEST}, 409)
    token = decrypt_token(master_key(), row)
    catalog = request.app.state.catalog
    try:
        manifest, warnings = await read_manifest(row.url, token, egress_allow(), catalog)
    except ManifestError as exc:
        row.manifest_error = str(exc)
        row.manifest_read_at = datetime.now(UTC)
        record(
            db,
            actor=admin.username,
            action="remote_server.manifest_failed",
            target=row.name,
            details={"id": str(row.id), "error": str(exc)[:500]},
        )
        await db.commit()
        return JSONResponse({"detail": "manifest_rejected", "info": str(exc)}, status_code=422)
    row.manifest = manifest
    row.manifest_error = warnings_text(warnings)
    row.manifest_read_at = datetime.now(UTC)
    record(
        db,
        actor=admin.username,
        action="remote_server.manifest_read",
        target=row.name,
        details={
            "id": str(row.id),
            "transforms": [t["id"] for t in manifest["transforms"]],
            "rejected": len(warnings),
        },
    )
    await db.commit()
    return {**server_out(row), "warnings": warnings}


@router.post("/api/admin/remote-servers/{server_id}/test")
async def test_server(server_id: str, request: Request, _: Admin, db: DB) -> dict[str, Any]:
    row = await load_server(db, server_id)
    token = decrypt_token(master_key(), row)
    if row.kind == "trx":
        out = await probe_trx(row.url, token or None, egress_allow())
        return {**out, "transforms": len((row.manifest or {}).get("transforms", []))}
    return await probe(row.url, token, egress_allow(), request.app.state.catalog)
