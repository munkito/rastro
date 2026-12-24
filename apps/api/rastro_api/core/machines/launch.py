"""Lanzar una ejecución de machine (F5-07; docs/api/F5.md §2.1). Lo usan la API (`manual`) y,
en el worker, los triggers y las programaciones (E5, E6).

Comprueba el autor (escritura y base jurídica), que la machine exista y esté disponible, que no
haya otra activa del autor en el grafo, las entradas y los disclaimers; congela la definición,
apunta las entradas como alcance y conjunto de trabajo iniciales y audita `machine.run`. Quien
llama confirma y después encola el primer avance (`events.enqueue_advance(pool, run.id, 0)`).
"""

import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.audit.log import record
from rastro_api.core.catalog.service import CatalogService
from rastro_api.core.machines import caps, scope
from rastro_api.core.machines.perms import author_problem
from rastro_api.core.machines.registry import MachineEntry, MachineRegistry
from rastro_api.core.machines.state import ACTIVE, MAX_DURATION
from rastro_api.core.machines.validation import (
    Transforms,
    check,
    confirm_steps,
    current_transforms,
    disclaimers,
    freeze,
    key_sources,
    optional_sources,
)
from rastro_api.core.transforms.registry import TransformRegistry
from rastro_api.core.transforms.runs import MAX_INPUTS, accepted_disclaimers, disclaimer_ok
from rastro_api.db.graph_models import Entity
from rastro_api.db.machine_models import MACHINE_RUN_ORIGINS, MachineRun
from rastro_api.db.models import Case, Graph, User

MAX_REF = 100


class LaunchRejected(Exception):
    def __init__(self, status: int, code: str, **extra: Any) -> None:
        super().__init__(code)
        self.status, self.code, self.extra = status, code, extra

    def body(self) -> dict[str, Any]:
        return {"detail": self.code, "info": "", **self.extra}


async def active_run(db: AsyncSession, graph_id: uuid.UUID, user_id: uuid.UUID) -> uuid.UUID | None:
    found: uuid.UUID | None = await db.scalar(
        select(MachineRun.id).where(
            MachineRun.graph_id == graph_id,
            MachineRun.created_by == user_id,
            MachineRun.status.in_(ACTIVE),
        )
    )
    return found


async def _check_user_cap(db: AsyncSession, user_id: uuid.UUID) -> None:
    """Tope de ejecuciones activas por usuario. El cerrojo del usuario dura hasta el `commit`:
    dos lanzamientos a la vez no se cuelan los dos por el último hueco."""
    await db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
        {"k": f"machine_runs:{user_id}"},
    )
    active = await db.scalar(
        select(func.count())
        .select_from(MachineRun)
        .where(MachineRun.created_by == user_id, MachineRun.status.in_(ACTIVE))
    )
    if (active or 0) >= caps.MAX_ACTIVE_RUNS_PER_USER:
        raise LaunchRejected(429, "machine_runs_limit", limit=caps.MAX_ACTIVE_RUNS_PER_USER)


async def _inputs(
    db: AsyncSession, catalog: CatalogService, graph: Graph, inputs: tuple[str, ...], raw: list[str]
) -> list[uuid.UUID]:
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


@dataclass(frozen=True)
class Plan:
    """Lo que se lanzaría (comprobación en seco, F7): definición congelada y su huella, entradas,
    pasos que pedirían confirmación y disclaimers sin aceptar."""

    entry: MachineEntry
    definition: dict[str, Any]
    sha: str
    ids: list[uuid.UUID]
    confirm_steps: list[dict[str, Any]]
    disclaimers: list[dict[str, Any]]
    transforms: Transforms


async def plan_launch(
    db: AsyncSession,
    *,
    machines: MachineRegistry,
    transforms: TransformRegistry,
    catalog: CatalogService,
    user: User,
    graph: Graph,
    case: Case,
    machine_ref: str,
    entity_ids: list[str],
    definition_sha256: str | None = None,
) -> Plan:
    """Todas las comprobaciones de `launch` sin escribir nada (ni aceptar disclaimers)."""
    if case.purged_at is not None:  # purgado por retención (F8-03): solo lectura
        raise LaunchRejected(409, "case_purged")
    if (problem := await author_problem(db, user, case)) is not None:
        raise LaunchRejected(403, problem)
    entry = await machines.get(db, machine_ref) if len(machine_ref) <= MAX_REF else None
    if entry is None:
        raise LaunchRejected(404, "not_found")
    defn = entry.defn
    if defn is None:
        raise LaunchRejected(409, "machine_unavailable", unavailable=[])
    definition, sha = freeze(defn, machine_ref)
    if definition_sha256 is not None and definition_sha256 != sha:
        raise LaunchRejected(409, "machine_changed", definition_sha256=sha)
    current = await current_transforms(db, transforms)
    chk = check(defn, catalog, current)
    if not chk.available:
        raise LaunchRejected(409, "machine_unavailable", unavailable=chk.unavailable(defn))
    if (other := await active_run(db, graph.id, user.id)) is not None:
        raise LaunchRejected(409, "machine_run_active", run_id=str(other))
    await _check_user_cap(db, user.id)
    ids = await _inputs(db, catalog, graph, defn.inputs, entity_ids)
    pending = [d for d in disclaimers(defn, current, await accepted_disclaimers(db, user))
               if not d["accepted"]]  # fmt: skip
    with_key = await key_sources(db, user.id, optional_sources(defn, current))
    steps = confirm_steps(defn, current, with_key)
    return Plan(entry, definition, sha, ids, steps, pending, current)


async def launch(
    db: AsyncSession,
    *,
    machines: MachineRegistry,
    transforms: TransformRegistry,
    catalog: CatalogService,
    user: User,
    graph: Graph,
    case: Case,
    machine_ref: str,
    entity_ids: list[str],
    confirm: bool = False,
    disclaimers_accepted: bool = False,
    origin: str = "manual",
    schedule_id: uuid.UUID | None = None,
    cache_not_before: datetime | None = None,
    definition_sha256: str | None = None,
    audit_extra: Mapping[str, Any] | None = None,
) -> MachineRun:
    """Crea la ejecución (en `queued`) o lanza `LaunchRejected` con el código del contrato.

    `definition_sha256`: la huella de la versión que se revisó (`fingerprint.of`). Si se da y ya
    no es la actual, `409 machine_changed`: `confirm` y `disclaimers_accepted` valían para otra.
    `audit_extra` (F7): campos más para `machine.run` (solicitud del agente y quién la aprobó)."""
    assert origin in MACHINE_RUN_ORIGINS
    plan = await plan_launch(
        db, machines=machines, transforms=transforms, catalog=catalog, user=user, graph=graph,
        case=case, machine_ref=machine_ref, entity_ids=entity_ids,
        definition_sha256=definition_sha256,
    )  # fmt: skip
    definition, sha, ids, pending = plan.definition, plan.sha, plan.ids, plan.disclaimers
    if pending and not disclaimers_accepted:
        raise LaunchRejected(
            428, "disclaimer_required",
            disclaimers=[{"transform": d["transform"], "text": d["text"]} for d in pending],
        )  # fmt: skip
    for d in pending:
        await disclaimer_ok(db, user, plan.transforms.specs[d["transform"]], accept=True)
    now = scope.now()
    run = MachineRun(
        id=uuid.uuid4(), graph_id=graph.id, case_id=case.id, machine_ref=machine_ref,
        definition=definition, definition_sha256=sha, origin=origin, schedule_id=schedule_id,
        status="queued", deadline_at=now + MAX_DURATION, confirmed=confirm,
        cache_not_before=cache_not_before, created_by=user.id, created_at=now, updated_at=now,
    )  # fmt: skip
    try:
        async with db.begin_nested():
            db.add(run)
            await db.flush()
    except IntegrityError:  # otra petición a la vez ganó el índice único parcial
        other = await active_run(db, graph.id, user.id)
        raise LaunchRejected(409, "machine_run_active", run_id=str(other)) from None
    await scope.record(db, run.id, 0, ids, ws_gen=0)
    record(
        db, actor=user.username, action="machine.run", case_id=case.id, target=machine_ref,
        details={
            "machine_run_id": str(run.id), "origin": origin, "machine_ref": machine_ref,
            "definition_sha256": sha, "graph_id": str(graph.id), "confirm": confirm,
            "input_entity_ids": [str(i) for i in ids],
            **({"schedule_id": str(schedule_id)} if schedule_id else {}),
            **(dict(audit_extra) if audit_extra else {}),
        },
    )  # fmt: skip
    return run
