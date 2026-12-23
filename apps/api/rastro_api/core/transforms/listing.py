"""Ficha de un transform y listado de los activos (servicio compartido por REST y MCP, F7 · E2)."""

from collections.abc import Sequence
from typing import Any

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.transforms import quota
from rastro_api.core.transforms.confirm import key_sources
from rastro_api.core.transforms.registry import TransformRegistry
from rastro_api.core.transforms.remote import is_remote, remote_fields, with_remotes
from rastro_api.core.transforms.runs import accepted_disclaimers, disclaimer_hash
from rastro_api.core.transforms.source_limits import spec_source
from rastro_api.db.models import User
from rastro_api.db.transform_models import TransformSettings
from rastro_api.settings import get_settings
from rastro_sdk import TransformSpec


def source_fields(reg: TransformRegistry, spec: TransformSpec) -> dict[str, Any]:
    """F6b-1 (docs/api/F6b-1.md §5): licencia y atribución de la fuente del transform y si exige
    `RASTRO_CONTACT_EMAIL` (y si falta)."""
    src = None
    if spec.source_id and not is_remote(spec):
        try:
            src = spec_source(reg.package_info, reg.package_of(spec.id), spec)
        except KeyError:
            src = None
    required = bool(src and src.needs_contact)
    return {
        "source_info": (
            {"id": src.key, "license": src.license, "attribution": src.attribution} if src else None
        ),
        "contact_email_required": required,
        "contact_email_missing": required and get_settings().contact_email is None,
    }


def spec_out(spec: TransformSpec, types: list[str], accepted: bool = False) -> dict[str, Any]:
    return {
        "id": spec.id,
        "version": spec.version,
        "display_name": spec.display_name,
        "description": spec.description,
        "set": spec.transform_set,
        "source": spec.source,
        "inputs": list(spec.inputs),
        "outputs": list(spec.outputs),
        "settings": {k: dict(v) for k, v in spec.settings.items()},
        "personal_data": spec.personal_data,
        "active": spec.active,
        "disclaimer": spec.disclaimer,
        "disclaimer_accepted": accepted,
        "requires_api_key": spec.requires_api_key,
        "optional_api_key": spec.optional_api_key,
        "applies_to": types,
        **remote_fields(spec),
    }


async def transform_card(
    db: AsyncSession,
    redis: Redis,
    user: User,
    spec: TransformSpec,
    types: list[str],
    *,
    accepted: bool = False,
) -> dict[str, Any]:
    """`spec_out` más la cuota: topes del administrador y lo ya gastado por el usuario (F2-07)."""
    item = spec_out(spec, types, accepted)
    admin = await db.get(TransformSettings, spec.id)
    item["quota"] = {
        "daily": admin.user_daily_quota if admin else None,
        "monthly": admin.user_monthly_quota if admin else None,
        "used": await quota.usage(redis, f"user:{user.id}:{spec.id}"),
    }
    return item


async def list_transforms(
    db: AsyncSession,
    redis: Redis,
    user: User,
    registry: TransformRegistry,
    types: Sequence[str] = (),
) -> list[dict[str, Any]]:
    """Los transforms activos; con `types`, solo los que aplican a alguno, y a cuáles.

    `registry` es el de la app: aquí se le añaden los remotos."""
    reg = await with_remotes(db, registry)
    enabled = await reg.enabled_ids(db)
    accepted = await accepted_disclaimers(db, user)
    picked = []
    for spec in reg.all():
        if spec.id not in enabled:
            continue
        applies = [t for t in types if reg.applies(spec, t)]
        if types and not applies:
            continue
        picked.append((spec, applies))
    # F6c (D4): si el usuario tiene la clave de la fuente (la suya o la de la organización)
    with_key = await key_sources(db, user.id, {k for s, _ in picked if (k := _key_source(s))})
    out = []
    for spec, applies in picked:
        ok = bool(spec.disclaimer) and (spec.id, disclaimer_hash(spec.disclaimer or "")) in accepted
        card = await transform_card(db, redis, user, spec, applies, accepted=ok)
        key = _key_source(spec)
        has_key = key is not None and key in with_key
        out.append({**card, **source_fields(reg, spec), "has_api_key": has_key})
    return out


def _key_source(spec: TransformSpec) -> str | None:
    """La fuente de cuya clave depende el transform (obligatoria u opcional)."""
    return spec.requires_api_key or spec.optional_api_key
