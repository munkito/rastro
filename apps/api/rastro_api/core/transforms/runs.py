"""Crear y cancelar ejecuciones de transforms (SYSTEM_DESIGN §2.5, pasos 1, 2 y 7).

Comprueba permisos, que el transform está activo y aplica a cada entidad, settings, disclaimer,
base jurídica (`personal_data`), clave de API y cuota del usuario. Crea la ejecución y un job por
entidad y lo audita (F2-15). Quien llama confirma y después encola los jobs.
"""

import hashlib
import uuid
from datetime import UTC, date, datetime
from typing import Any

from redis.asyncio import Redis
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.audit.log import record
from rastro_api.core.secrets import keys
from rastro_api.core.transforms import quota
from rastro_api.core.transforms.registry import TransformRegistry
from rastro_api.db.graph_models import Entity
from rastro_api.db.models import Case, Graph, User
from rastro_api.db.transform_models import (
    DisclaimerAcceptance,
    TransformJob,
    TransformRun,
    TransformSettings,
)
from rastro_sdk import TransformSpec
from rastro_sdk.transform import SETTING_TYPES

LIMITS = (12, 50, 256, 1000, 10000)
MAX_INPUTS = 1000
CANCEL_TTL = 24 * 3600


class RunRejected(Exception):
    def __init__(self, status: int, code: str, detail: str = "") -> None:
        super().__init__(code)
        self.status, self.code, self.detail = status, code, detail


def legal_basis_ok(case: Case, today: date | None = None) -> bool:
    """Base jurídica válida: caso abierto y fecha de revisión no vencida (decisión del usuario)."""
    today = today or datetime.now(UTC).date()
    return case.status == "open" and (case.review_date is None or case.review_date >= today)


def disclaimer_hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


async def disclaimer_ok(db: AsyncSession, user: User, spec: TransformSpec, *, accept: bool) -> bool:
    """Se acepta una vez por usuario, transform y texto (PROMPT §6.1); la aceptación se audita."""
    assert spec.disclaimer
    key = (user.id, spec.id, disclaimer_hash(spec.disclaimer))
    if await db.get(DisclaimerAcceptance, key) is not None:
        return True
    if not accept:
        return False
    db.add(DisclaimerAcceptance(user_id=key[0], transform_id=key[1], text_sha256=key[2]))
    record(
        db,
        actor=user.username,
        action="transform.disclaimer_accepted",
        target=spec.id,
        details={"text_sha256": key[2]},
    )
    return True


async def accepted_disclaimers(db: AsyncSession, user: User) -> set[tuple[str, str]]:
    rows = await db.execute(
        select(DisclaimerAcceptance.transform_id, DisclaimerAcceptance.text_sha256).where(
            DisclaimerAcceptance.user_id == user.id
        )
    )
    return {(t, h) for t, h in rows.all()}


def merge_settings(
    spec: TransformSpec,
    admin: dict[str, Any],
    given: dict[str, Any],
    *,
    from_admin: bool = False,
) -> dict[str, Any]:
    """Valores por defecto, después los del admin y por último los de la petición, con su tipo.

    Un setting `admin_only` (por ejemplo, una URL que el worker visita) solo lo fija el admin:
    una petición de ejecución que lo traiga se rechaza y nunca pisa el valor del admin.
    """
    for key in given:
        if key not in spec.settings:
            raise RunRejected(422, "unknown_setting", key)
        if spec.settings[key].get("admin_only") and not from_admin:
            raise RunRejected(403, "admin_only_setting", key)
    for key, value in given.items():
        decl = spec.settings[key]
        kinds = SETTING_TYPES[decl["type"]]
        if not isinstance(value, kinds) or (isinstance(value, bool) and decl["type"] != "boolean"):
            raise RunRejected(422, "invalid_setting", key)
        if isinstance(value, str) and len(value) > 1000:
            raise RunRejected(422, "invalid_setting", key)
    known = {k: v for k, v in admin.items() if k in spec.settings}
    return {**spec.settings_defaults(), **known, **given}


async def create_run(
    db: AsyncSession,
    redis: Redis,
    *,
    registry: TransformRegistry,
    master: bytes,
    user: User,
    graph: Graph,
    case: Case,
    transform_id: str,
    entity_ids: list[str],
    limit: int,
    settings: dict[str, Any],
    disclaimer_accepted: bool,
) -> tuple[TransformRun, list[TransformJob]]:
    spec = registry.get(transform_id)
    if spec is None or transform_id not in await registry.enabled_ids(db):
        raise RunRejected(404, "transform_not_found")
    if limit not in LIMITS:
        raise RunRejected(422, "invalid_limit")
    try:
        ids = list(dict.fromkeys(uuid.UUID(e) for e in entity_ids))
    except (ValueError, TypeError):
        raise RunRejected(422, "invalid_entity_id") from None
    if not 1 <= len(ids) <= MAX_INPUTS:
        raise RunRejected(422, "invalid_entity_count")
    rows = (
        await db.execute(
            select(Entity.id, Entity.type_id).where(Entity.graph_id == graph.id, Entity.id.in_(ids))
        )
    ).all()
    if len(rows) != len(ids):
        raise RunRejected(422, "entity_not_found")
    if any(not registry.applies(spec, t) for _, t in rows):
        raise RunRejected(422, "not_applicable")
    admin = await db.get(TransformSettings, spec.id)
    merged = merge_settings(spec, admin.settings if admin else {}, settings)
    if spec.disclaimer and not await disclaimer_ok(db, user, spec, accept=disclaimer_accepted):
        raise RunRejected(428, "disclaimer_required", spec.disclaimer)
    if spec.personal_data and not legal_basis_ok(case):
        record(
            db,
            actor=user.username,
            action="transform.rejected",
            case_id=case.id,
            target=spec.id,
            details={"reason": "legal_basis_required"},
        )
        await db.commit()
        raise RunRejected(403, "legal_basis_required")
    if (
        spec.requires_api_key
        and await keys.resolve_key(db, master, spec.requires_api_key, user.id) is None
    ):
        raise RunRejected(409, "api_key_missing", spec.requires_api_key)
    try:
        await quota.consume(
            redis,
            f"user:{user.id}:{spec.id}",
            daily=admin.user_daily_quota if admin else None,
            monthly=admin.user_monthly_quota if admin else None,
            amount=len(ids),
        )
    except quota.QuotaExceeded as exc:
        raise RunRejected(429, "quota_exceeded", f"{exc.period}:{exc.limit}") from None
    run = TransformRun(
        id=uuid.uuid4(),
        graph_id=graph.id,
        case_id=case.id,
        transform_id=spec.id,
        transform_version=spec.version,
        settings=merged,
        limit=limit,
        status="queued",
        total=len(ids),
        finished=0,
        failed=0,
        created_by=user.id,
    )
    db.add(run)
    await db.flush()  # sin relationship, el orden de inserción no está garantizado
    jobs = [TransformJob(id=uuid.uuid4(), run_id=run.id, input_entity_id=i) for i in ids]
    db.add_all(jobs)
    record(
        db,
        actor=user.username,
        action="transform.run",
        case_id=case.id,
        target=spec.id,
        details={
            "run_id": str(run.id),
            "version": spec.version,
            "limit": limit,
            "graph_id": str(graph.id),
            "input_entity_ids": [str(i) for i in ids],
        },
    )
    await db.flush()
    return run, jobs


def cancel_key(run_id: uuid.UUID) -> str:
    return f"run:{run_id}:cancel"


async def cancel_run(db: AsyncSession, redis: Redis, run: TransformRun) -> None:
    """Marca para el worker (cancelación cooperativa) y cancela los jobs que aún no empezaron."""
    await redis.set(cancel_key(run.id), "1", ex=CANCEL_TTL)
    await db.execute(
        update(TransformJob)
        .where(TransformJob.run_id == run.id, TransformJob.status == "queued")
        .values(status="cancelled", finished_at=datetime.now(UTC))
    )
    if run.status in ("queued", "running"):
        run.status = "cancelled"
