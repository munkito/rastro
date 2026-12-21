"""Cuándo una ejecución pide que una persona la confirme (F5-11; F7-PLAN §1.4).

Una sola regla para las dos fases:

- **F5**, pasos de una machine (`step_reasons`): `api_key` (gasta cuota de una fuente: clave
  obligatoria, u opcional con clave disponible) y `personal_data`.
- **F7**, propuestas del agente (`agent_reasons`): `personal_data`, `quota` (lo mismo que
  `api_key` o una cuota por usuario puesta por el admin), `disclaimer` (sin aceptar) y `active`
  (deja rastro en el objetivo; pregunta Q1).
"""

import uuid

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.db.transform_models import ApiKey, TransformSettings
from rastro_sdk import TransformSpec

# Q1 (F7-PLAN §6): los transforms activos también piden aprobación al agente.
ACTIVE_NEEDS_APPROVAL = True


async def key_sources(db: AsyncSession, user_id: uuid.UUID, sources: set[str]) -> set[str]:
    """De estas fuentes, las que tienen clave para el usuario (la suya o la de la organización)."""
    if not sources:
        return set()
    rows = await db.scalars(
        select(ApiKey.source_id).where(
            ApiKey.source_id.in_(sorted(sources)),
            or_(ApiKey.owner_user_id == user_id, ApiKey.owner_user_id.is_(None)),
        )
    )
    return set(rows.all())


def spends_key(spec: TransformSpec, with_key: set[str]) -> bool:
    """Gasta cuota de una fuente: clave obligatoria, u opcional y el usuario tiene una."""
    return bool(spec.requires_api_key) or bool(
        spec.optional_api_key and spec.optional_api_key in with_key
    )


def step_reasons(spec: TransformSpec, with_key: set[str]) -> list[str]:
    """Por qué un paso de machine con este transform pide confirmación (F5-11)."""
    reasons = []
    if spends_key(spec, with_key):
        reasons.append("api_key")
    if spec.personal_data:
        reasons.append("personal_data")
    return reasons


def agent_reasons(
    spec: TransformSpec, with_key: set[str], *, user_quota: bool, disclaimer_pending: bool
) -> list[str]:
    """Por qué una propuesta del agente con este transform espera aprobación (vacío: no)."""
    reasons = []
    if spec.personal_data:
        reasons.append("personal_data")
    if spends_key(spec, with_key) or user_quota:
        reasons.append("quota")
    if disclaimer_pending:
        reasons.append("disclaimer")
    if spec.active and ACTIVE_NEEDS_APPROVAL:
        reasons.append("active")
    return reasons


def has_user_quota(admin: TransformSettings | None) -> bool:
    return admin is not None and (
        admin.user_daily_quota is not None or admin.user_monthly_quota is not None
    )
