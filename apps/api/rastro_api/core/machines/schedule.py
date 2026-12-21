"""Programaciones de machines (F5-18; F5-PLAN §1.7; docs/api/F5.md §5): validación del cron y
la zona horaria, comprobación al crear o activar, próximas ejecuciones y la vista de la API.

Todo se guarda en UTC; la zona solo sirve para calcular la próxima ejecución (`next_fire`).
Al crear o activar se confirma (F5-PLAN §1.5): si la machine tiene pasos que gastan cuota o
tratan datos personales, hace falta `confirm: true`, y sus disclaimers deben estar aceptados.
"""

import uuid
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.catalog.service import CatalogService
from rastro_api.core.machines.launch import LaunchRejected
from rastro_api.core.machines.registry import MachineEntry, MachineRegistry
from rastro_api.core.machines.validation import (
    check,
    confirm_steps,
    current_transforms,
    disclaimers,
    key_sources,
    optional_sources,
)
from rastro_api.core.transforms.registry import TransformRegistry
from rastro_api.core.transforms.runs import MAX_INPUTS, accepted_disclaimers, disclaimer_ok
from rastro_api.db.graph_models import Entity
from rastro_api.db.machine_models import MachineSchedule, MachineSettings
from rastro_api.db.models import Graph, User
from rastro_api.settings import get_settings
from rastro_sdk.machines.cron import CronError, CronSpec, next_fire, parse

RETRY_WINDOW = timedelta(hours=1)
MAX_TZ = 64
MAX_PER_GRAPH = 100
STOP_REASONS = (
    "legal_basis", "access_lost", "input_missing", "machine_missing", "machine_unavailable",
    "disclaimer_required", "cron_invalid",
)  # fmt: skip


def parse_cron(text: str) -> CronSpec:
    try:
        return parse(text)
    except CronError as exc:
        problem = {"code": exc.code, "message": exc.message}
        raise LaunchRejected(422, "cron_invalid", problem=problem) from None


def check_tz(tz: str) -> str:
    if not tz or len(tz) > MAX_TZ or tz != tz.strip():
        raise LaunchRejected(422, "tz_invalid")
    try:
        ZoneInfo(tz)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        raise LaunchRejected(422, "tz_invalid") from None
    return tz


def next_runs(spec: CronSpec, tz: str, after: datetime, n: int = 3) -> list[datetime]:
    out: list[datetime] = []
    at = after
    try:
        for _ in range(n):
            at = next_fire(spec, at, tz)
            out.append(at)
    except CronError:
        pass
    return out


async def schedules_enabled(db: AsyncSession) -> bool:
    """La variable (`RASTRO_MACHINE_SCHEDULES=off`) manda sobre el interruptor del admin."""
    if not get_settings().machine_schedules:
        return False
    row = await db.get(MachineSettings, 1)
    return row is None or row.schedules_enabled


async def input_ids(
    db: AsyncSession, catalog: CatalogService, graph: Graph, inputs: tuple[str, ...], raw: list[str]
) -> list[uuid.UUID]:
    """Entradas como al lanzar: ids válidos, del grafo y de un tipo de entrada (con herencia)."""
    try:
        ids = list(dict.fromkeys(uuid.UUID(str(e)) for e in raw))
    except (ValueError, TypeError, AttributeError):
        raise LaunchRejected(422, "invalid_entity_id") from None
    if not 1 <= len(ids) <= MAX_INPUTS:
        raise LaunchRejected(422, "invalid_entity_count")
    rows = (
        await db.execute(
            select(Entity.id, Entity.type_id).where(Entity.graph_id == graph.id, Entity.id.in_(ids))
        )
    ).all()
    if len(rows) != len(ids):
        raise LaunchRejected(422, "entity_not_found")
    for _, type_id in rows:
        if not any(catalog.transform_applies(i, type_id) for i in inputs):
            raise LaunchRejected(422, "not_applicable")
    return ids


async def machine_for(
    db: AsyncSession,
    machines: MachineRegistry,
    transforms: TransformRegistry,
    catalog: CatalogService,
    ref: str,
) -> MachineEntry:
    """La machine, que debe existir (404) y poder lanzarse ahora (409 `machine_unavailable`)."""
    entry = await machines.get(db, ref) if len(ref) <= 100 else None
    if entry is None:
        raise LaunchRejected(404, "not_found")
    if entry.defn is None:
        raise LaunchRejected(409, "machine_unavailable", unavailable=[])
    chk = check(entry.defn, catalog, await current_transforms(db, transforms))
    if not chk.available:
        raise LaunchRejected(409, "machine_unavailable", unavailable=chk.unavailable(entry.defn))
    return entry


async def confirm_check(
    db: AsyncSession,
    entry: MachineEntry,
    transforms: TransformRegistry,
    *,
    author: User,
    requester: User,
    confirm: bool,
    disclaimers_accepted: bool,
) -> None:
    """428 `confirmation_required` sin `confirm` si algún paso la pide (con las claves del
    autor), y 428 `disclaimer_required` si el autor no aceptó todos. Solo el propio autor puede
    aceptarlos (`disclaimers_accepted`); se apuntan y auditan como al lanzar."""
    assert entry.defn is not None
    current = await current_transforms(db, transforms)
    with_key = await key_sources(db, author.id, optional_sources(entry.defn, current))
    steps = confirm_steps(entry.defn, current, with_key)
    if steps and not confirm:
        reasons = sorted({r for s in steps for r in s["reasons"]})
        raise LaunchRejected(428, "confirmation_required", reasons=reasons, confirm_steps=steps)
    accepted = await accepted_disclaimers(db, author)
    pending = [d for d in disclaimers(entry.defn, current, accepted) if not d["accepted"]]
    if pending and not (disclaimers_accepted and author.id == requester.id):
        raise LaunchRejected(
            428, "disclaimer_required",
            disclaimers=[{"transform": d["transform"], "text": d["text"]} for d in pending],
        )  # fmt: skip
    for d in pending:
        await disclaimer_ok(db, author, current.specs[d["transform"]], accept=True)


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def schedule_out(
    s: MachineSchedule, *, username: str | None, display_name: str | None, now: datetime
) -> dict[str, Any]:
    upcoming: list[datetime] = []
    if s.enabled and s.next_run_at is not None:
        try:
            spec = parse(s.cron)
        except CronError:
            spec = None
        if spec is not None:
            first = max(s.next_run_at, now)
            upcoming = [s.next_run_at, *next_runs(spec, s.tz, first, 2)]
    return {
        "id": str(s.id),
        "graph_id": str(s.graph_id),
        "machine_ref": s.machine_ref,
        "display_name": display_name or s.machine_ref,
        "cron": s.cron,
        "tz": s.tz,
        "entity_ids": [str(i) for i in s.input_entity_ids],
        "enabled": s.enabled,
        "confirmed": s.confirmed,
        "webhook_id": str(s.webhook_id) if s.webhook_id else None,
        "next_run_at": _iso(s.next_run_at),
        "next_runs": [_iso(d) for d in upcoming],
        "last_run_id": str(s.last_run_id) if s.last_run_id else None,
        "retry_until": _iso(s.retry_until),
        "stopped_reason": s.stopped_reason,
        "created_by": {"id": str(s.created_by), "username": username},
        "created_at": _iso(s.created_at),
        "updated_at": _iso(s.updated_at),
    }
