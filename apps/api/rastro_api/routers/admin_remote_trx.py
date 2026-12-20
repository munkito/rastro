"""Transforms de un servidor TRX, escritos a mano por el admin (F6 · E4, docs/api/F6.md).

TRX no tiene listado estándar: `PUT /api/admin/remote-servers/{id}/transforms` guarda la lista
(validada como un manifiesto, con `trx_name`) en el mismo sitio que el manifiesto leído de un
servidor `rastro`. Solo `admin`, con CSRF; auditado.
"""

from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from rastro_api.core.audit.log import record
from rastro_api.core.auth.deps import DB, require_roles
from rastro_api.core.transforms.remote_manifest import MAX_TRANSFORMS
from rastro_api.core.transforms.trx_manifest import TrxListError, parse_trx_transforms
from rastro_api.db.models import User
from rastro_api.routers.admin_remote import load_server, server_out

router = APIRouter(tags=["admin"])
Admin = Annotated[User, Depends(require_roles("admin"))]


class TransformsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    transforms: Annotated[list[Any], Field(max_length=MAX_TRANSFORMS)]


@router.put("/api/admin/remote-servers/{server_id}/transforms")
async def set_transforms(
    server_id: str, body: TransformsIn, request: Request, admin: Admin, db: DB
) -> Any:
    row = await load_server(db, server_id)
    if row.kind != "trx":
        return JSONResponse({"detail": "not_trx"}, status_code=409)
    try:
        manifest = parse_trx_transforms(body.transforms, request.app.state.catalog)
    except TrxListError as exc:
        return JSONResponse(
            {"detail": "transforms_invalid", "info": exc.problems[:50]}, status_code=422
        )
    row.manifest = manifest
    row.manifest_error = None
    row.manifest_read_at = datetime.now(UTC)
    record(
        db,
        actor=admin.username,
        action="remote_server.transforms_set",
        target=row.name,
        details={"id": str(row.id), "transforms": [t["id"] for t in manifest["transforms"]]},
    )
    await db.commit()
    return server_out(row)
