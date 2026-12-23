"""Asistente de credenciales (F6b-2, ADR 0016): fuentes con clave y comprobar una clave.

`GET /api/admin/key-sources` lista las fuentes con `auth: api_key` o `account` de los paquetes
cargados, con dónde se consigue la clave y si se puede comprobar. `POST
/api/admin/api-keys/{fuente}/check` comprueba la clave que se manda (sin guardarla) o, sin cuerpo,
la de la organización ya guardada. La clave nunca vuelve en la respuesta ni va a la auditoría.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from rastro_api.core.audit.log import record
from rastro_api.core.auth.deps import DB, RedisDep, require_roles
from rastro_api.core.auth.ratelimit import hit_window
from rastro_api.core.secrets import key_check, keys
from rastro_api.core.transforms.registry import TransformRegistry
from rastro_api.db.models import User
from rastro_api.db.transform_models import ApiKey, PackageState
from rastro_api.routers.admin_transforms import SourcePath, registry, valid_sources
from rastro_api.routers.common import master_key

router = APIRouter(tags=["admin"])
Admin = Annotated[User, Depends(require_roles("admin"))]
CHECKS_PER_MINUTE = 10
KEYED = {"api_key", "account"}


class CheckIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    secret: str | None = Field(default=None, max_length=key_check.MAX_KEY)


def keyed_sources(reg: TransformRegistry) -> list[tuple[str, dict[str, Any]]]:
    """(paquete, entrada del manifiesto) de cada fuente con clave."""
    out = []
    for pkg, info in sorted(reg.package_info.items()):
        for raw in info.get("source_meta", {}).values():
            if raw.get("auth") in KEYED:
                out.append((pkg, raw))
    return out


def _find(reg: TransformRegistry, source_id: str) -> tuple[str, dict[str, Any]] | None:
    found = [(p, r) for p, r in keyed_sources(reg) if r["id"] == source_id]
    return next((x for x in found if "key_check" in x[1]), found[0] if found else None)


@router.get("/api/admin/key-sources")
async def list_key_sources(request: Request, _: Admin, db: DB) -> list[dict[str, Any]]:
    reg = registry(request)
    org = set(
        (await db.scalars(select(ApiKey.source_id).where(ApiKey.owner_user_id.is_(None)))).all()
    )
    states = dict((await db.execute(select(PackageState.id, PackageState.enabled))).all())
    rows = []
    for pkg, raw in keyed_sources(reg):
        check = raw.get("key_check")
        info = reg.package_info.get(pkg, {})
        rows.append(
            {
                "source_id": raw["id"],
                "package": pkg,
                "package_name": info.get("name", pkg),
                "package_enabled": bool(states.get(pkg, reg.package_defaults.get(pkg, True))),
                "disclaimer": info.get("disclaimer"),
                "auth": raw.get("auth"),
                "docs_url": raw.get("docs_url"),
                "key_url": raw.get("key_url"),
                "signup_url": raw.get("signup_url"),
                "license": raw.get("license"),
                "quota": raw.get("quota"),
                "checkable": isinstance(check, dict),
                "check_cost": check.get("cost", "none") if isinstance(check, dict) else None,
                "configured": raw["id"] in org,
            }
        )
    return rows


@router.post("/api/admin/api-keys/{source_id}/check")
async def check_org_key(
    source_id: SourcePath, body: CheckIn, request: Request, admin: Admin, db: DB, redis: RedisDep
) -> dict[str, Any]:
    reg = registry(request)
    if source_id not in valid_sources(reg):
        raise HTTPException(422, "unknown_source")
    found = _find(reg, source_id)
    if found is None or not isinstance(found[1].get("key_check"), dict):
        raise HTTPException(422, "no_key_check")
    try:
        check = key_check.parse_key_check(found[1]["key_check"])
    except key_check.KeyCheckError:
        raise HTTPException(422, "invalid_key_check") from None
    secret = body.secret
    stored = secret is None
    if secret is None:
        resolved = await keys.org_secret(db, master_key(), source_id)
        if resolved is None:
            raise HTTPException(404, "no_key")
        secret = resolved
    if await hit_window(redis, f"rl:keycheck:{admin.id}", 60) > CHECKS_PER_MINUTE:
        raise HTTPException(429, "rate_limited")
    try:
        result = await key_check.check_key(check, secret)
    except key_check.KeyCheckError:
        raise HTTPException(422, "invalid_secret") from None
    record(
        db,
        actor=admin.username,
        action="api_key.checked",
        target=source_id,
        details={"result": result, "stored": stored, "cost": check.cost},
    )
    await db.commit()
    return {"source_id": source_id, "result": result, "stored": stored}
