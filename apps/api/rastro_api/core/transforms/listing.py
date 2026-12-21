"""Ficha de un transform y listado de los activos (servicio compartido por REST y MCP, F7 · E2)."""

from collections.abc import Sequence
from typing import Any

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.transforms import quota
from rastro_api.core.transforms.registry import TransformRegistry
from rastro_api.core.transforms.remote import remote_fields, with_remotes
from rastro_api.core.transforms.runs import accepted_disclaimers, disclaimer_hash
from rastro_api.db.models import User
from rastro_api.db.transform_models import TransformSettings
from rastro_sdk import TransformSpec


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
    out = []
    for spec in reg.all():
        if spec.id not in enabled:
            continue
        applies = [t for t in types if reg.applies(spec, t)]
        if types and not applies:
            continue
        ok = bool(spec.disclaimer) and (spec.id, disclaimer_hash(spec.disclaimer or "")) in accepted
        out.append(await transform_card(db, redis, user, spec, applies, accepted=ok))
    return out
