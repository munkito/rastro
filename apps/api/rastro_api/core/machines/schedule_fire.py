"""Disparar una programación vencida y cerrar sus ejecuciones terminadas (F5-18, F5-19).

Lo llama el barrido del worker (`rastro_worker/schedule_tick.py`) con la fila bloqueada y un
reloj inyectado. Quien llama confirma y después encola el primer avance de la ejecución y las
entregas de webhook (`notify.enqueue`).

- Corre como el autor de la programación. Antes de lanzar se comprueba la base jurídica del caso
  con la fecha del reloj; `launch` vuelve a comprobar autor, machine, entradas y disclaimers.
- Si el autor ya tiene una ejecución activa en el grafo (otra programada o una manual), se
  reintenta en cada barrido durante 1 h (`retry_until`) y después se salta con aviso.
- Cualquier otro rechazo la detiene (`enabled: false`, `stopped_reason`) con aviso.
- Caché (F5-19): solo entradas posteriores al final de la ejecución anterior de la programación.
- Si la definición cambió desde que el autor la confirmó (`fingerprint`), pierde `confirmed`,
  se audita `schedule.machine_changed` y se le avisa una vez (`schedule_machine_changed`); la
  ejecución pide entonces la confirmación implícita de F5-11 antes de cada paso sensible.
"""

import uuid
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.audit.log import record
from rastro_api.core.catalog.service import CatalogService
from rastro_api.core.machines import diff, fingerprint, notify
from rastro_api.core.machines.launch import LaunchRejected, launch
from rastro_api.core.machines.perms import can_write
from rastro_api.core.machines.registry import MachineRegistry
from rastro_api.core.machines.schedule import RETRY_WINDOW
from rastro_api.core.transforms.registry import TransformRegistry
from rastro_api.core.transforms.runs import legal_basis_ok
from rastro_api.db.machine_models import MachineRun, MachineSchedule
from rastro_api.db.models import Case, Graph, User
from rastro_sdk.machines.cron import CronError, next_fire, parse

# rechazo de `launch` → motivo de parada
STOP_FOR = {
    "forbidden": "access_lost", "legal_basis_required": "legal_basis",
    "not_found": "machine_missing", "machine_unavailable": "machine_unavailable",
    "entity_not_found": "input_missing", "not_applicable": "input_missing",
    "invalid_entity_id": "input_missing", "invalid_entity_count": "input_missing",
    "disclaimer_required": "disclaimer_required", "case_purged": "legal_basis",
}  # fmt: skip
# rechazos que no paran la programación: se reintentan en el barrido (ventana de `RETRY_WINDOW`)
RETRY_CODES = ("machine_run_active", "machine_runs_limit")


@dataclass
class Fired:
    outcome: str  # launched, retry, skipped, stopped
    run: MachineRun | None = None
    deliveries: list[notify.Delivery] = field(default_factory=list)


@dataclass(frozen=True)
class Engines:
    machines: MachineRegistry
    transforms: TransformRegistry
    catalog: CatalogService


def _audit(
    db: AsyncSession, sched: MachineSchedule, case_id: uuid.UUID, user: User | None, action: str,
    **details: object,
) -> None:  # fmt: skip
    record(
        db, actor=user.username if user else "?", actor_kind="machine", action=action,
        case_id=case_id, target=sched.machine_ref,
        details={"schedule_id": str(sched.id), "graph_id": str(sched.graph_id), **details},
    )  # fmt: skip


async def stop(
    db: AsyncSession, sched: MachineSchedule, reason: str, *, case_id: uuid.UUID,
    user: User | None, now: datetime,
) -> list[notify.Delivery]:  # fmt: skip
    sched.enabled, sched.stopped_reason = False, reason
    sched.next_run_at = sched.retry_until = None
    sched.updated_at = now
    _audit(db, sched, case_id, user, "schedule.stopped", reason=reason)
    return await notify.send(db, sched, "schedule_stopped", case_id=case_id, at=now, reason=reason)


async def stop_for_machine(
    db: AsyncSession, machine_ref: str, *, user: User | None, now: datetime
) -> list[notify.Delivery]:
    """La machine se borró: detiene sus programaciones encendidas con `machine_missing` y aviso.
    Las entregas de webhook se encolan tras confirmar (`notify.enqueue`)."""
    rows = (
        await db.execute(
            select(MachineSchedule, Graph.case_id)
            .join(Graph, Graph.id == MachineSchedule.graph_id)
            .where(MachineSchedule.machine_ref == machine_ref, MachineSchedule.enabled)
            .with_for_update(of=MachineSchedule)
        )
    ).all()
    out: list[notify.Delivery] = []
    for sched, case_id in rows:
        out += await stop(db, sched, "machine_missing", case_id=case_id, user=user, now=now)
    return out


async def _skip(
    db: AsyncSession, sched: MachineSchedule, case_id: uuid.UUID, user: User | None, now: datetime
) -> list[notify.Delivery]:
    sched.retry_until = None
    sched.next_run_at = next_fire(parse(sched.cron), now, sched.tz)
    sched.updated_at = now
    _audit(db, sched, case_id, user, "schedule.skipped", reason="run_active")
    return await notify.send(
        db, sched, "schedule_skipped", case_id=case_id, at=now, reason="run_active"
    )


async def _check_definition(
    db: AsyncSession, sched: MachineSchedule, eng: Engines, case_id: uuid.UUID, user: User,
    now: datetime,
) -> tuple[str | None, list[notify.Delivery]]:  # fmt: skip
    """Huella actual y, si cambió desde la confirmada, deja de estar confirmada y avisa. Una fila
    anterior a la huella (`NULL`) adopta la actual sin aviso."""
    fp = fingerprint.of(await eng.machines.get(db, sched.machine_ref))
    if fp is None or sched.definition_sha256 == fp:
        return fp, []
    out: list[notify.Delivery] = []
    if sched.definition_sha256 is not None:
        was = sched.confirmed
        sched.confirmed = False
        _audit(db, sched, case_id, user, "schedule.machine_changed", was_confirmed=was,
               definition_sha256=fp)  # fmt: skip
        out = await notify.send(
            db, sched, "schedule_machine_changed", case_id=case_id, at=now,
            reason="machine_changed",
        )  # fmt: skip
    sched.definition_sha256, sched.updated_at = fp, now
    return fp, out


async def _cache_not_before(db: AsyncSession, sched: MachineSchedule) -> datetime | None:
    row = (
        await db.execute(
            select(MachineRun.finished_at, MachineRun.created_at)
            .where(MachineRun.schedule_id == sched.id)
            .order_by(MachineRun.created_at.desc())
            .limit(1)
        )
    ).one_or_none()
    if row is None:
        return None
    finished: datetime | None = row.finished_at
    started: datetime = row.created_at
    return finished or started


async def fire(db: AsyncSession, sched: MachineSchedule, eng: Engines, now: datetime) -> Fired:
    graph = await db.get(Graph, sched.graph_id)
    assert graph is not None  # el borrado del grafo borra sus programaciones
    case = await db.get(Case, graph.case_id)
    assert case is not None
    user = await db.get(User, sched.created_by)

    async def stopped(reason: str) -> Fired:
        out = await stop(db, sched, reason, case_id=case.id, user=user, now=now)
        return Fired("stopped", deliveries=out)

    try:
        spec = parse(sched.cron)
    except CronError:
        return await stopped("cron_invalid")
    if not legal_basis_ok(case, today=now.date()):
        return await stopped("legal_basis")
    if user is None or not await can_write(db, user, case):
        return await stopped("access_lost")
    fp, changed = await _check_definition(db, sched, eng, case.id, user, now)
    try:
        run = await launch(
            db, machines=eng.machines, transforms=eng.transforms, catalog=eng.catalog,
            user=user, graph=graph, case=case, machine_ref=sched.machine_ref,
            entity_ids=[str(i) for i in sched.input_entity_ids], confirm=sched.confirmed,
            origin="schedule", schedule_id=sched.id,
            cache_not_before=await _cache_not_before(db, sched), definition_sha256=fp,
        )  # fmt: skip
    except LaunchRejected as exc:
        if exc.code == "machine_changed":  # cambió entre la comprobación y el lanzamiento
            return Fired("retry", deliveries=changed)
        if exc.code not in RETRY_CODES:
            out = await stopped(STOP_FOR.get(exc.code, "machine_unavailable"))
            out.deliveries = changed + out.deliveries
            return out
        if sched.retry_until is None:
            sched.retry_until = now + RETRY_WINDOW
            sched.updated_at = now
            return Fired("retry", deliveries=changed)
        if now < sched.retry_until:
            return Fired("retry", deliveries=changed)
        return Fired("skipped", deliveries=changed + await _skip(db, sched, case.id, user, now))
    sched.last_run_id, sched.retry_until = run.id, None
    sched.next_run_at = next_fire(spec, now, sched.tz)
    sched.updated_at = now
    return Fired("launched", run=run, deliveries=changed)


async def close_run(
    db: AsyncSession, run: MachineRun, sched: MachineSchedule, *, catalog: CatalogService,
    now: datetime, budget: diff.Budget | None = None,
) -> list[notify.Delivery]:  # fmt: skip
    """Diff de una ejecución programada terminada (`done`) y su aviso si cambió algo."""
    d = await diff.apply(db, run, sched, catalog=catalog, at=now, budget=budget)
    if d.baseline or not (d.new or d.gone):
        return []
    return await notify.send(
        db, sched, "schedule_diff", case_id=run.case_id, at=now, run_id=run.id, counts=d.counts()
    )
