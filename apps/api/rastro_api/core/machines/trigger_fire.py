"""Disparo de los triggers de una fila de `graph_triggers` (F5-16, F5-17; F5-PLAN §1.6). Lo llama
el barrido del worker (`rastro_worker/triggers_tick.py`) con el interruptor global encendido.

En una transacción, con la fila bloqueada (`FOR UPDATE SKIP LOCKED`):

1. quien lo activó debe seguir activo y con escritura en el caso; si no, se desactiva
   (`access_lost`). Si la machine ya no existe, `machine_missing`;
2. al encender tras un apagado se descarta lo anterior a la última hora; un cursor más de 24 h
   atrasado salta a lo más reciente. Las dos cosas, con aviso (`trigger_skipped`);
3. lee las entidades nuevas desde el cursor y descarta las de profundidad ≥ 3, las que crearon
   las ejecuciones de esta misma machine, las que ya no están, las que no cumplen `when` y
   aquellas a las que el transform no se aplica;
4. reserva el tope por grafo y hora; lo que no cabe se salta, con `trigger.throttled` y aviso
   una vez por hora;
5. crea una ejecución de transform por trigger y profundidad (≤ 1.000 entradas) como quien lo
   activó, con `origin` (`trigger_ref`, `trigger_depth` = profundidad + 1);
6. avanza el cursor. Si no puede disparar (base jurídica, machine no disponible, confirmación
   que falta), el cursor avanza igual y no se lanza nada.

Si la definición cambió desde la activación (`fingerprint`), la fila pierde `confirmed` (si sus
triggers piden confirmación, ya no disparan) y se audita `trigger.machine_changed` y se avisa a
quien la activó, una vez (`trigger_machine_changed`). Se reconfirma volviendo a activarla.

Devuelve los ids de los jobs creados, para encolarlos tras confirmar.
"""

import itertools
import sys
import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.audit.log import record
from rastro_api.core.catalog.service import CatalogService
from rastro_api.core.machines import (
    fingerprint,
    scope,
    trigger_scan,
    trigger_settings,
    triggers,
    view_batches,
)
from rastro_api.core.machines.expr_budget import SWEEP_BUDGET, BudgetExhausted, Meter
from rastro_api.core.machines.perms import can_write
from rastro_api.core.machines.registry import MachineRegistry
from rastro_api.core.machines.validation import check, current_transforms
from rastro_api.core.transforms.registry import TransformRegistry
from rastro_api.core.transforms.runs import (
    MAX_INPUTS,
    RunOrigin,
    RunRejected,
    create_run,
    legal_basis_ok,
)
from rastro_api.db.machine_models import GraphTrigger
from rastro_api.db.models import Case, Graph, User
from rastro_api.logging_setup import log
from rastro_sdk.machines import ExprError, parse
from rastro_sdk.machines.model import MachineDef

MAX_DEPTH = 3  # solo dispara con profundidad < 3
DEFAULT_LIMIT = 12


@dataclass
class FireDeps:
    redis: Redis
    registry: TransformRegistry  # con los remotos
    catalog: CatalogService
    master: bytes
    machines: MachineRegistry
    per_hour: int
    resume_cutoff: datetime | None  # al encender tras un apagado: ahora - 1 h


@dataclass
class Loaded:
    row: GraphTrigger
    graph: Graph
    case: Case
    user: User | None


async def _load(db: AsyncSession, graph_id: uuid.UUID, ref: str) -> Loaded | None:
    row = await db.scalar(
        select(GraphTrigger)
        .where(GraphTrigger.graph_id == graph_id, GraphTrigger.machine_ref == ref)
        .with_for_update(skip_locked=True)
    )
    if row is None or not row.enabled:
        return None
    graph = await db.get(Graph, graph_id)
    case = await db.get(Case, graph.case_id) if graph is not None else None
    if graph is None or case is None:
        return None
    user = await db.get(User, row.enabled_by) if row.enabled_by is not None else None
    return Loaded(row, graph, case, user)


async def _skip_old(db: AsyncSession, t: Loaded, head: int, cutoff: datetime | None) -> None:
    """Descarta lo pendiente anterior a la última hora (al encender) o, con el cursor más de
    24 h atrasado, salta a lo más reciente. Avisa a quien lo activó."""
    row, gid = t.row, t.graph.id
    if cutoff is not None:
        last = await trigger_scan.last_before(db, gid, row.cursor_seq, head, cutoff)
        reason, new = "resumed", last
    else:
        first = await trigger_scan.first_created_at(db, gid, row.cursor_seq)
        late = first is not None and first < scope.now() - trigger_settings.LAG_LIMIT
        reason, new = "lagging", head if late else None
    if new is None or new <= row.cursor_seq:
        return
    skipped = new - row.cursor_seq
    log.warning("trigger.skipped", graph_id=str(gid), machine_ref=row.machine_ref,
                reason=reason, skipped_ops=skipped)  # fmt: skip
    triggers.notify(db, row, "trigger_skipped", t.case.id, reason=reason, skipped_ops=skipped)
    row.cursor_seq = new


def _check_definition(db: AsyncSession, t: Loaded, fp: str | None) -> None:
    """Si la definición cambió desde la activación, deja de estar confirmada y avisa. Una fila
    anterior a la huella (`NULL`) adopta la actual sin aviso."""
    row = t.row
    if fp is None or row.definition_sha256 == fp:
        return
    if row.definition_sha256 is not None:
        was, row.confirmed = row.confirmed, False
        assert t.user is not None
        record(
            db, actor=t.user.username, actor_kind="machine", action="trigger.machine_changed",
            case_id=t.case.id, target=row.machine_ref,
            details={"graph_id": str(row.graph_id), "machine_ref": row.machine_ref,
                     "was_confirmed": was, "definition_sha256": fp},
        )  # fmt: skip
        triggers.notify(db, row, "trigger_machine_changed", t.case.id, reason="machine_changed")
    row.definition_sha256, row.updated_at = fp, scope.now()


async def _blocked(
    db: AsyncSession, deps: FireDeps, t: Loaded, defn: MachineDef | None
) -> str | None:
    """Por qué no puede disparar ahora (el cursor avanza igual), o `None`."""
    if defn is None:
        return "machine_unavailable"
    if not legal_basis_ok(t.case):
        return "legal_basis_required"
    current = await current_transforms(db, deps.registry)
    if not check(defn, deps.catalog, current).available:
        return "machine_unavailable"
    assert t.user is not None
    if await triggers.confirm_needed(db, t.user.id, defn, current) and not t.row.confirmed:
        return "confirmation_required"
    return None


Groups = dict[tuple[int, int], list[uuid.UUID]]  # (índice del trigger, profundidad) -> entradas


async def _choose(
    db: AsyncSession,
    deps: FireDeps,
    t: Loaded,
    defn: MachineDef,
    found: list[trigger_scan.NewEntity],
    *,
    budget: int = SWEEP_BUDGET,
    max_bytes: int | None = None,
) -> tuple[Groups, int | None]:
    """Evalúa los `when` por operación, entidad a entidad y con todos los triggers. Si el coste
    total pasa de `budget` nodos, deja sin evaluar la operación en curso y las siguientes y
    devuelve en `resume` el `seq` de esa operación: el cursor se queda justo antes y el resto se
    procesa en el barrido siguiente, sin perder nada. La primera operación se evalúa entera
    aunque pase del tope (así siempre hay avance). Igual con los bytes de propiedades leídos
    (`max_bytes`, por defecto `view_batches.SWEEP_MAX_BYTES`): se leen por tandas acotadas y,
    si la tanda siguiente no cabe, se corta en esa operación (auditoría 21/12, F4)."""
    meter = Meter(budget)
    ref = t.row.machine_ref
    runs = await trigger_scan.origins(db, {n.run_id for n in found if n.run_id is not None})
    views = trigger_scan.ViewWindow(
        db, t.graph.id, view_batches.SWEEP_MAX_BYTES if max_bytes is None else max_bytes
    )
    await views.prepare([n.entity_id for n in found])
    ready: list[tuple[int, Any, set[uuid.UUID]]] = []
    for i, trig in enumerate(defn.triggers):
        spec = deps.registry.get(trig.run)
        if spec is None:
            continue
        try:
            ready.append((i, (spec, parse(trig.when)), set()))
        except ExprError:
            continue
    groups: Groups = defaultdict(list)
    done_ops = 0
    for seq, op in itertools.groupby(found, key=lambda n: n.seq):
        staged: list[tuple[int, int, uuid.UUID]] = []
        try:
            for n in op:
                origin = runs.get(n.run_id) if n.run_id else None
                depth = origin.depth if origin else 0
                if depth >= MAX_DEPTH:
                    continue
                if origin is not None and origin.trigger_ref == ref:
                    continue  # sin auto-disparo
                view = await views.get(n.entity_id, unlimited=done_ops == 0)
                if view is None:
                    continue
                await meter.tick()
                for i, (spec, expr), seen in ready:
                    if n.entity_id in seen or not deps.registry.applies(spec, view.type_id):
                        continue
                    if _matches(meter, expr, view, unlimited=done_ops == 0):
                        staged.append((i, depth, n.entity_id))
        except (BudgetExhausted, trigger_scan.PropsBudgetExhausted) as exc:
            event = (
                "trigger.expr_budget"
                if isinstance(exc, BudgetExhausted)
                else "trigger.props_budget"
            )
            log.warning(event, graph_id=str(t.graph.id), machine_ref=ref,
                        budget=budget, max_bytes=views.max_bytes, resume_seq=seq)  # fmt: skip
            return groups, seq
        done_ops += 1
        meter.budget = budget  # el levantamiento de `_matches` valía solo para la primera operación
        for i, depth, eid in staged:
            groups[(i, depth)].append(eid)
            next(s for j, _, s in ready if j == i).add(eid)
    return groups, None


def _matches(meter: Meter, expr: Any, view: Any, *, unlimited: bool) -> bool:
    try:
        try:
            return meter.evaluate(expr, view)
        except BudgetExhausted:
            if not unlimited:
                raise
            meter.budget = (
                sys.maxsize
            )  # primera operación: se evalúa entera (`_choose` lo restaura)
            return meter.evaluate(expr, view)
    except BudgetExhausted:
        raise
    except ExprError:  # también ExprCostExceeded de una sola evaluación
        return False


async def _budget(
    redis: Redis, db: AsyncSession, deps: FireDeps, t: Loaded, groups: Groups
) -> Groups:
    total = sum(len(v) for v in groups.values())
    took = await trigger_settings.take_budget(redis, t.graph.id, total, deps.per_hour)
    if took < total and await trigger_settings.first_throttle(redis, t.graph.id):
        row = t.row
        assert t.user is not None
        record(
            db, actor=t.user.username, actor_kind="machine", action="trigger.throttled",
            case_id=t.case.id, target=row.machine_ref,
            details={"graph_id": str(t.graph.id), "machine_ref": row.machine_ref,
                     "limit": deps.per_hour, "skipped": total - took},
        )  # fmt: skip
        triggers.notify(db, row, "trigger_throttled", t.case.id, counts={"skipped": total - took},
                        limit=deps.per_hour)  # fmt: skip
    out: Groups = {}
    for key in sorted(groups):
        if took <= 0:
            break
        out[key] = groups[key][:took]
        took -= len(out[key])
    return out


async def _launch(
    db: AsyncSession, deps: FireDeps, t: Loaded, defn: MachineDef, groups: Groups
) -> list[uuid.UUID]:
    jobs: list[uuid.UUID] = []
    assert t.user is not None
    for (i, depth), ids in groups.items():
        trig = defn.triggers[i]
        for start in range(0, len(ids), MAX_INPUTS):
            try:
                async with db.begin_nested():
                    _, created = await create_run(
                        db, deps.redis, registry=deps.registry, master=deps.master,
                        user=t.user, graph=t.graph, case=t.case, transform_id=trig.run,
                        entity_ids=[str(e) for e in ids[start : start + MAX_INPUTS]],
                        limit=trig.limit or DEFAULT_LIMIT, settings={},
                        disclaimer_accepted=False,
                        origin=RunOrigin(trigger_depth=depth + 1, trigger_ref=t.row.machine_ref),
                    )  # fmt: skip
            except RunRejected as exc:
                log.warning("trigger.rejected", graph_id=str(t.graph.id),
                            machine_ref=t.row.machine_ref, code=exc.code)  # fmt: skip
                continue
            jobs += [j.id for j in created]
    return jobs


async def fire(db: AsyncSession, deps: FireDeps, graph_id: uuid.UUID, ref: str) -> list[uuid.UUID]:
    """Procesa una fila activa. Quien llama confirma y después encola los jobs devueltos."""
    t = await _load(db, graph_id, ref)
    if t is None:
        return []
    if not await can_write(db, t.user, t.case):
        triggers.disable(db, t.row, "access_lost", user=t.user, case_id=t.case.id)
        return []
    entry = await deps.machines.get(db, ref)
    if entry is None:
        triggers.disable(db, t.row, "machine_missing", user=t.user, case_id=t.case.id)
        return []
    _check_definition(db, t, fingerprint.of(entry))
    head = await trigger_scan.head_seq(db, graph_id)
    if head <= t.row.cursor_seq:
        return []
    await _skip_old(db, t, head, deps.resume_cutoff)
    if head <= t.row.cursor_seq:
        return []
    found, t.row.cursor_seq = await trigger_scan.read_new(db, graph_id, t.row.cursor_seq, head)
    if not found:
        return []
    if (why := await _blocked(db, deps, t, entry.defn)) is not None:
        log.info("trigger.blocked", graph_id=str(graph_id), machine_ref=ref, reason=why)
        return []
    assert entry.defn is not None
    groups, resume = await _choose(db, deps, t, entry.defn, found)
    if resume is not None:  # presupuesto agotado: lo demás, en el barrido siguiente
        t.row.cursor_seq = resume - 1
    if not groups:
        return []
    groups = await _budget(deps.redis, db, deps, t, groups)
    return await _launch(db, deps, t, entry.defn, groups)


RESUME = trigger_settings.RESUME_WINDOW


def resume_cutoff(now: datetime, resumed: bool) -> datetime | None:
    return now - RESUME if resumed else None
