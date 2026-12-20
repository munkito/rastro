"""Paquetes instalables: listar, instalar (fichero o URL) y desinstalar (F6 · E5, docs/api/F6.md).

Solo `admin`, con CSRF como el resto. Instalar y desinstalar suben la generación del catálogo:
esta instancia recarga en el acto y las demás (API y worker) en su siguiente comprobación.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Path, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from starlette.datastructures import FormData, UploadFile
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.requests import Request as StarletteRequest

from rastro_api.core.audit.log import record
from rastro_api.core.auth.deps import DB, require_roles
from rastro_api.core.packages import install as installer
from rastro_api.core.packages import signature
from rastro_api.core.packages.errors import Rejected
from rastro_api.core.packages.fetch import FetchError, check_url, download, public_url
from rastro_api.core.packages.runtime import CatalogRuntime, refresh_state
from rastro_api.db.models import User
from rastro_api.db.package_models import InstalledPackage
from rastro_api.db.remote_models import RemoteServer
from rastro_api.routers.admin_remote import egress_allow
from rastro_api.routers.imports import read_capped
from rastro_api.settings import get_settings

router = APIRouter(tags=["admin"])
Admin = Annotated[User, Depends(require_roles("admin"))]
PackageId = Annotated[str, Path(pattern=r"^[a-z][a-z0-9_]{0,31}$")]
FORM_OVERHEAD = 64 * 1024  # cabeceras multipart, la firma y los campos sí/no
MAX_SIG_BYTES = 1024
_TRUE, _FALSE = {"true", "1", "on", "yes"}, {"false", "0", "off", "no", ""}


class FromUrlIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    url: Annotated[str, Field(min_length=1, max_length=2048)]
    sig_url: Annotated[str | None, Field(min_length=1, max_length=2048)] = None
    accept_terms: bool = False
    allow_unsigned: bool = False


def runtime(request: Request) -> CatalogRuntime:
    rt: CatalogRuntime = request.app.state.catalog_rt
    return rt


def _server_out(s: RemoteServer) -> dict[str, Any]:
    return {
        "id": str(s.id),
        "name": s.name,
        "kind": s.kind,
        "url": s.url,
        "enabled": s.enabled,
        "has_token": bool(s.token_enc),
        "transforms": len((s.manifest or {}).get("transforms", [])),
    }


def package_out(
    row: InstalledPackage, servers: list[RemoteServer], broken: list[str] | None = None
) -> dict[str, Any]:
    return {
        "id": row.id,
        "name": row.name,
        "version": row.version,
        "source": row.source,
        "url": row.source_url,
        "signer": row.signer,
        "signed": row.signer is not None,
        "sha256": row.sha256,
        "bytes": row.size,
        "types": len(row.type_ids),
        "type_ids": list(row.type_ids),
        "servers": [_server_out(s) for s in sorted(servers, key=lambda s: s.name)],
        "terms_accepted": row.terms_sha256 is not None,
        "disclaimer": row.manifest.get("disclaimer"),
        "installed_at": row.installed_at.isoformat() if row.installed_at else None,
        "broken": broken,
    }


@router.get("/api/admin/packages")
async def list_packages(request: Request, _: Admin, db: DB) -> dict[str, Any]:
    rt = runtime(request)
    catalog = request.app.state.catalog
    info = getattr(request.app.state.transforms, "package_info", {})
    out: list[dict[str, Any]] = [
        {
            "id": pid,
            "name": info.get(pid, {}).get("name", pid),
            "version": info.get(pid, {}).get("version"),
            "source": "builtin",
            "url": None,
            "signer": None,
            "signed": None,
            "sha256": None,
            "bytes": None,
            "types": catalog.count_for_package(pid),
            "type_ids": None,
            "servers": [],
            "terms_accepted": None,
            "disclaimer": None,
            "installed_at": None,
            "broken": None,
        }
        for pid in sorted(rt.builtin_ids)
    ]
    rows = (await db.scalars(select(InstalledPackage).order_by(InstalledPackage.id))).all()
    servers = (
        await db.scalars(select(RemoteServer).where(RemoteServer.package_id.is_not(None)))
    ).all()
    for row in rows:
        own = [s for s in servers if s.package_id == row.id]
        out.append(package_out(row, own, rt.broken.get(row.id)))
    return {
        "packages": out,
        "trusted_keys": len(signature.trusted_keys()),
        "generation": rt.generation,
    }


def _flag(form: FormData, name: str) -> bool:
    value = form.get(name, "")
    if not isinstance(value, str) or value.strip().lower() not in _TRUE | _FALSE:
        raise HTTPException(422, f"{name}_invalid")
    return value.strip().lower() in _TRUE


async def _read_form(request: Request, limit: int) -> FormData:
    """El formulario con un tope total: Starlette no limita el tamaño de un fichero."""
    body = await read_capped(request, limit + FORM_OVERHEAD, "package_too_large")
    sent = False

    async def receive() -> dict[str, Any]:
        nonlocal sent
        if sent:
            return {"type": "http.disconnect"}
        sent = True
        return {"type": "http.request", "body": body, "more_body": False}

    replay = StarletteRequest(request.scope, receive)
    try:
        return await replay.form(max_files=2, max_fields=4, max_part_size=4096)
    except StarletteHTTPException as exc:  # multipart mal formado, demasiadas partes...
        raise HTTPException(422, "multipart_invalid") from exc


async def _upload_part(form: FormData, name: str, limit: int) -> bytes | None:
    part = form.get(name)
    if part is None:
        return None
    if isinstance(part, UploadFile):
        data = await part.read(limit + 1)
    else:
        data = part.encode()
    if len(data) > limit:
        raise HTTPException(413, "package_too_large" if name == "file" else "signature_too_large")
    return data


async def _finish_install(
    request: Request, db: DB, admin: User, up: installer.Upload
) -> JSONResponse:
    max_bytes = get_settings().package_max_bytes
    actor = admin.username  # tras un rollback, `admin` caduca
    try:
        row, servers = await installer.install(db, runtime(request), up, admin, max_bytes=max_bytes)
        await db.commit()
    except Rejected as exc:
        await db.rollback()
        await _audit_rejected(db, actor, exc, up)
        return JSONResponse(exc.body(), status_code=exc.status)
    await refresh_state(request.app.state, force=True)
    return JSONResponse(package_out(row, servers), status_code=201)


async def _audit_rejected(db: DB, actor: str, exc: Rejected, up: installer.Upload) -> None:
    record(
        db,
        actor=actor,
        action="package.install_rejected",
        target=None,
        details={
            "code": exc.code,
            "info": exc.message[:300],
            "sha256": installer.sha256(up.data) if up.data else None,
            "bytes": len(up.data),
            "source": up.source,
            "url": up.url,
            "signed": up.signature is not None,
        },
    )
    await db.commit()


@router.post("/api/admin/packages", status_code=201)
async def install_upload(request: Request, admin: Admin, db: DB) -> JSONResponse:
    """multipart/form-data: `file` (el .zip), `sig` (opcional), `accept_terms`, `allow_unsigned`."""
    max_bytes = get_settings().package_max_bytes
    form = await _read_form(request, max_bytes)
    try:
        data = await _upload_part(form, "file", max_bytes)
        sig = await _upload_part(form, "sig", MAX_SIG_BYTES)
        if data is None:
            raise HTTPException(422, "file_required")
        up = installer.Upload(
            data=data,
            signature=sig or None,
            accept_terms=_flag(form, "accept_terms"),
            allow_unsigned=_flag(form, "allow_unsigned"),
            source="upload",
        )
    finally:
        await form.close()
    return await _finish_install(request, db, admin, up)


@router.post("/api/admin/packages/from-url", status_code=201)
async def install_from_url(body: FromUrlIn, request: Request, admin: Admin, db: DB) -> JSONResponse:
    max_bytes = get_settings().package_max_bytes
    try:
        url = check_url(body.url)
        sig_url = check_url(body.sig_url) if body.sig_url else None
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    shown = public_url(url)
    try:
        data = await download(url, max_bytes=max_bytes, allow=egress_allow(), what="paquete")
        sig = (
            await download(sig_url, max_bytes=MAX_SIG_BYTES, allow=egress_allow(), what="firma")
            if sig_url
            else None
        )
    except FetchError as exc:
        up = installer.Upload(b"", None, body.accept_terms, body.allow_unsigned, "url", shown)
        rejected = Rejected(exc.status, exc.code, exc.message)
        await _audit_rejected(db, admin.username, rejected, up)
        return JSONResponse(rejected.body(), status_code=exc.status)
    up = installer.Upload(
        data=data,
        signature=sig,
        accept_terms=body.accept_terms,
        allow_unsigned=body.allow_unsigned,
        source="url",
        url=shown,
    )
    return await _finish_install(request, db, admin, up)


@router.delete("/api/admin/packages/{package_id}")
async def uninstall(package_id: PackageId, request: Request, admin: Admin, db: DB) -> Any:
    try:
        out = await installer.uninstall(db, runtime(request), package_id, admin)
        await db.commit()
    except Rejected as exc:
        await db.rollback()
        return JSONResponse(exc.body(), status_code=exc.status)
    await refresh_state(request.app.state, force=True)
    return out
