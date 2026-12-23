"""Administración de transforms y claves de API (F2-14).

Activar paquetes y transforms, ajustes globales y cuotas, y claves de API de la organización
(solo admin) o del usuario (cada uno las suyas). El secreto de una clave nunca se devuelve ni se
registra: ni en las respuestas, ni en la auditoría, ni en los errores de validación.
"""

import hashlib
import re
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Path, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator
from sqlalchemy import select

from rastro_api.core.audit.log import record
from rastro_api.core.auth.deps import DB, CurrentUser, require_roles
from rastro_api.core.secrets import keys
from rastro_api.core.transforms.listing import source_fields
from rastro_api.core.transforms.registry import TransformRegistry
from rastro_api.core.transforms.remote import remote_fields, with_remotes
from rastro_api.core.transforms.runs import RunRejected, merge_settings
from rastro_api.db.models import User
from rastro_api.db.transform_models import PackageState, TransformSettings
from rastro_api.routers.common import master_key

router = APIRouter(tags=["admin"])
Admin = Annotated[User, Depends(require_roles("admin"))]

MAX_CACHE_TTL = 30 * 24 * 3600
MAX_QUOTA = 1_000_000
MAX_SECRET = 4096
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
Quota = Annotated[int | None, Field(ge=1, le=MAX_QUOTA)]


class PackageIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool
    accept_terms: StrictBool = False  # F6b-2 (D2): condiciones de un paquete apagado por defecto


class TransformIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool | None = None
    settings: dict[str, Any] | None = Field(default=None, max_length=50)
    cache_ttl: Annotated[int | None, Field(ge=0, le=MAX_CACHE_TTL)] = None
    timeout: Annotated[int | None, Field(ge=1, le=300)] = None
    user_daily_quota: Quota = None
    user_monthly_quota: Quota = None


class KeyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_id: str = Field(min_length=1, max_length=64, pattern=r"^[a-z0-9][a-z0-9._-]*$")
    secret: str = Field(min_length=1, max_length=MAX_SECRET)
    daily_quota: Quota = None
    monthly_quota: Quota = None

    @field_validator("secret")
    @classmethod
    def no_control_chars(cls, v: str) -> str:
        if _CONTROL.search(v):
            raise ValueError("control_characters")
        return v


class MyKeyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_id: str = Field(min_length=1, max_length=64, pattern=r"^[a-z0-9][a-z0-9._-]*$")
    secret: str = Field(min_length=1, max_length=MAX_SECRET)

    @field_validator("secret")
    @classmethod
    def no_control_chars(cls, v: str) -> str:
        if _CONTROL.search(v):
            raise ValueError("control_characters")
        return v


def registry(request: Request) -> TransformRegistry:
    reg: TransformRegistry = request.app.state.transforms
    return reg


def valid_sources(reg: TransformRegistry) -> set[str]:
    """Fuentes que aceptan clave: las que piden los transforms y las de los manifiestos."""
    out = {k for s in reg.all() for k in (s.requires_api_key, s.optional_api_key) if k}
    for info in reg.package_info.values():
        out.update(info["sources"])
    return out


# mismo patrón que en los cuerpos: un NUL u otro carácter raro es 422, no un 500 de la BD
SourcePath = Annotated[str, Path(min_length=1, max_length=64, pattern=r"^[a-z0-9][a-z0-9._-]*$")]


def _require_source(reg: TransformRegistry, source_id: str) -> None:
    if source_id not in valid_sources(reg):
        raise HTTPException(422, "unknown_source")


@router.get("/api/admin/transforms")
async def list_admin(request: Request, _: Admin, db: DB) -> dict[str, Any]:
    reg = await with_remotes(db, registry(request))
    pkg_rows = {r.id: r for r in (await db.scalars(select(PackageState))).all()}
    tr_rows = {r.transform_id: r for r in (await db.scalars(select(TransformSettings))).all()}
    pkg_on = {
        p: pkg_rows[p].enabled if p in pkg_rows else d for p, d in reg.package_defaults.items()
    }
    packages = [
        {
            "id": p,
            "name": reg.package_info.get(p, {}).get("name", p),
            "version": reg.package_info.get(p, {}).get("version"),
            "enabled": pkg_on[p],
            "enabled_by_default": d,
            "disclaimer": reg.package_info.get(p, {}).get("disclaimer"),
        }
        for p, d in sorted(reg.package_defaults.items())
    ]
    transforms = []
    for spec in reg.all():
        row = tr_rows.get(spec.id)
        own = row.enabled if row else True
        pkg = reg.package_of(spec.id)
        transforms.append(
            {
                "id": spec.id,
                "display_name": spec.display_name,
                "description": spec.description,
                "set": spec.transform_set,
                "source": spec.source,
                "package": pkg,
                "enabled": pkg_on.get(pkg, True) and own,  # un remoto no tiene paquete
                "own_enabled": own,
                "personal_data": spec.personal_data,
                "active": spec.active,
                "requires_api_key": spec.requires_api_key,
                "optional_api_key": spec.optional_api_key,
                "settings_schema": {k: dict(v) for k, v in spec.settings.items()},
                "default_cache_ttl": spec.cache_ttl,
                "default_timeout": spec.timeout,
                **source_fields(reg, spec),
                "settings": row.settings if row else {},
                "cache_ttl": row.cache_ttl if row else None,
                "timeout": row.timeout if row else None,
                "user_daily_quota": row.user_daily_quota if row else None,
                "user_monthly_quota": row.user_monthly_quota if row else None,
                **remote_fields(spec),
            }
        )
    return {"packages": packages, "transforms": transforms}


@router.put("/api/admin/packages/{package_id}", response_model=None)
async def set_package(
    package_id: str, body: PackageIn, request: Request, admin: Admin, db: DB
) -> dict[str, Any] | JSONResponse:
    reg = registry(request)
    if package_id not in reg.package_defaults:
        raise HTTPException(404, "not_found")
    terms = reg.package_info.get(package_id, {}).get("disclaimer")
    needs_terms = body.enabled and terms and not reg.package_defaults[package_id]
    # el 422 lleva el texto de las condiciones, para mostrarlo (F6b2-02)
    if needs_terms and not body.accept_terms:
        return JSONResponse(
            status_code=422, content={"detail": "terms_not_accepted", "terms": terms}
        )
    row = await db.get(PackageState, package_id)
    if row is None:
        row = PackageState(id=package_id, enabled=body.enabled)
        db.add(row)
    row.enabled = body.enabled
    row.updated_at = datetime.now(UTC)
    record(
        db,
        actor=admin.username,
        action="package.updated",
        target=package_id,
        details={"enabled": body.enabled},
    )
    if needs_terms:
        record(
            db,
            actor=admin.username,
            action="package.terms_accepted",
            target=package_id,
            details={"text_sha256": hashlib.sha256(str(terms).encode()).hexdigest()},
        )
    await db.commit()
    return {"id": package_id, "enabled": body.enabled}


@router.put("/api/admin/transforms/{transform_id}")
async def set_transform(
    transform_id: str, body: TransformIn, request: Request, admin: Admin, db: DB
) -> dict[str, Any]:
    spec = (await with_remotes(db, registry(request))).get(transform_id)
    if spec is None:
        raise HTTPException(404, "not_found")
    sent = body.model_fields_set
    if body.settings is not None:
        try:
            merge_settings(spec, {}, body.settings, from_admin=True)
        except RunRejected as exc:
            raise HTTPException(422, f"{exc.code}: {exc.detail}") from None
    row = await db.get(TransformSettings, transform_id)
    if row is None:
        row = TransformSettings(transform_id=transform_id, enabled=True, settings={})
        db.add(row)
    changes: dict[str, Any] = {}
    if body.enabled is not None:
        row.enabled = changes["enabled"] = body.enabled
    if body.settings is not None:
        row.settings = body.settings
        changes["settings"] = sorted(body.settings)  # solo los nombres, no los valores
    for field in ("cache_ttl", "timeout", "user_daily_quota", "user_monthly_quota"):
        if field in sent:
            setattr(row, field, getattr(body, field))
            changes[field] = getattr(body, field)
    row.updated_at = datetime.now(UTC)
    record(
        db, actor=admin.username, action="transform.updated", target=transform_id, details=changes
    )
    await db.commit()
    return {"id": transform_id, "changed": sorted(changes)}


def _key_out(row: dict[str, Any], owners: dict[str, str]) -> dict[str, Any]:
    owner_id = row["owner_user_id"]
    return {
        "id": row["id"],
        "source_id": row["source_id"],
        "owner": owners.get(owner_id) if owner_id else None,
        "scope": "user" if owner_id else "org",
        "daily_quota": row["daily_quota"],
        "monthly_quota": row["monthly_quota"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


async def _owners(db: DB) -> dict[str, str]:
    return {str(i): n for i, n in (await db.execute(select(User.id, User.username))).all()}


@router.get("/api/admin/api-keys")
async def list_org_keys(_: Admin, db: DB) -> list[dict[str, Any]]:
    owners = await _owners(db)
    return [_key_out(r, owners) for r in await keys.list_keys(db)]


@router.put("/api/admin/api-keys", status_code=200)
async def set_org_key(body: KeyIn, request: Request, admin: Admin, db: DB) -> dict[str, Any]:
    _require_source(registry(request), body.source_id)
    await keys.store_key(
        db,
        master_key(),
        source_id=body.source_id,
        secret=body.secret,
        created_by=admin.id,
        daily_quota=body.daily_quota,
        monthly_quota=body.monthly_quota,
    )
    record(
        db,
        actor=admin.username,
        action="api_key.set",
        target=body.source_id,
        details={
            "scope": "org",
            "daily_quota": body.daily_quota,
            "monthly_quota": body.monthly_quota,
        },
    )
    await db.commit()
    return {"source_id": body.source_id, "scope": "org"}


@router.delete("/api/admin/api-keys/{source_id}", status_code=204)
async def delete_org_key(source_id: SourcePath, admin: Admin, db: DB) -> None:
    if not await keys.delete_key(db, source_id=source_id):
        raise HTTPException(404, "not_found")
    record(
        db,
        actor=admin.username,
        action="api_key.deleted",
        target=source_id,
        details={"scope": "org"},
    )
    await db.commit()


@router.get("/api/me/api-keys")
async def list_my_keys(user: CurrentUser, db: DB) -> list[dict[str, Any]]:
    owners = {str(user.id): user.username}
    return [_key_out(r, owners) for r in await keys.list_keys(db, owner_user_id=user.id)]


@router.get("/api/me/api-key-sources")
async def my_key_sources(request: Request, _: CurrentUser) -> list[str]:
    return sorted(valid_sources(registry(request)))


@router.put("/api/me/api-keys")
async def set_my_key(body: MyKeyIn, request: Request, user: CurrentUser, db: DB) -> dict[str, Any]:
    _require_source(registry(request), body.source_id)
    await keys.store_key(
        db,
        master_key(),
        source_id=body.source_id,
        secret=body.secret,
        created_by=user.id,
        owner_user_id=user.id,
    )
    record(
        db,
        actor=user.username,
        action="api_key.set",
        target=body.source_id,
        details={"scope": "user"},
    )
    await db.commit()
    return {"source_id": body.source_id, "scope": "user"}


@router.delete("/api/me/api-keys/{source_id}", status_code=204)
async def delete_my_key(source_id: SourcePath, user: CurrentUser, db: DB) -> None:
    if not await keys.delete_key(db, source_id=source_id, owner_user_id=user.id):
        raise HTTPException(404, "not_found")
    record(
        db,
        actor=user.username,
        action="api_key.deleted",
        target=source_id,
        details={"scope": "user"},
    )
    await db.commit()
