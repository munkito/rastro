"""Activación de los triggers de una machine en un grafo (F5-16; docs/api/F5.md §4).

Los triggers se declaran en la machine pero solo actúan en un grafo si alguien con escritura los
activa (`graph_triggers`). Corren como quien los activó. Activar:

- exige escritura en el caso y base jurídica; la machine debe existir, estar disponible y
  declarar triggers;
- pide `confirm: true` si algún transform de sus triggers gasta cuota de una clave o trata datos
  personales (F5-11: en triggers se confirma al activarlos) y los disclaimers aceptados;
- pone el cursor en la última operación del grafo: lo que ya había no dispara.

El barrido (`trigger_fire.py`) desactiva la fila si quien la activó pierde la escritura
(`access_lost`) o si la machine ya no existe (`machine_missing`), lo audita y le avisa.
"""

import uuid
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.audit.log import record
from rastro_api.core.catalog.service import CatalogService
from rastro_api.core.machines import caps, fingerprint, scope, trigger_scan
from rastro_api.core.machines.launch import MAX_REF, LaunchRejected
from rastro_api.core.machines.perms import author_problem
from rastro_api.core.machines.registry import (
    CUSTOM_PREFIX,
    MachineEntry,
    MachineRegistry,
    parse_custom_ref,
)
from rastro_api.core.machines.validation import (
    Transforms,
    check,
    confirm_reasons,
    current_transforms,
    key_sources,
)
from rastro_api.core.transforms.registry import TransformRegistry
from rastro_api.core.transforms.runs import accepted_disclaimers, disclaimer_hash, disclaimer_ok
from rastro_api.db.machine_models import GraphTrigger
from rastro_api.db.models import Case, Graph, User
from rastro_api.db.notification_models import Notification
from rastro_sdk.machines.model import MachineDef

DISABLED_REASONS = ("access_lost", "machine_missing")


def trigger_specs(defn: MachineDef, transforms: Transforms) -> list[Any]:
    """Las especificaciones de los transforms de sus triggers, una vez cada una."""
    out: dict[str, Any] = {}
    for trig in defn.triggers:
        spec = transforms.specs.get(trig.run)
        if spec is not None:
            out.setdefault(spec.id, spec)
    return list(out.values())


async def confirm_needed(
    db: AsyncSession, user_id: uuid.UUID, defn: MachineDef, transforms: Transforms
) -> list[str]:
    """Por qué activar estos triggers pide confirmación (`api_key`, `personal_data`)."""
    specs = trigger_specs(defn, transforms)
    optional = {s.optional_api_key for s in specs if s.optional_api_key}
    with_key = await key_sources(db, user_id, optional)
    reasons: dict[str, None] = {}
    for spec in specs:
        reasons.update(dict.fromkeys(confirm_reasons(spec, with_key)))
    return sorted(reasons)


async def _check_enable(
    db: AsyncSession,
    *,
    transforms: TransformRegistry,
    catalog: CatalogService,
    user: User,
    entry: MachineEntry,
    confirm: bool,
    disclaimers_accepted: bool,
) -> bool:
    """Lanza `LaunchRejected` si no se puede activar; devuelve si queda confirmado."""
    defn = entry.defn
    if defn is None:
        raise LaunchRejected(409, "machine_unavailable", unavailable=[])
    current = await current_transforms(db, transforms)
    chk = check(defn, catalog, current)
    if not chk.available:
        raise LaunchRejected(409, "machine_unavailable", unavailable=chk.unavailable(defn))
    if not defn.triggers:
        raise LaunchRejected(422, "no_triggers")
    reasons = await confirm_needed(db, user.id, defn, current)
    if reasons and not confirm:
        raise LaunchRejected(428, "confirmation_required", reasons=reasons)
    accepted = await accepted_disclaimers(db, user)
    pending = [
        s for s in trigger_specs(defn, current)
        if s.disclaimer and (s.id, disclaimer_hash(s.disclaimer)) not in accepted
    ]  # fmt: skip
    if pending and not disclaimers_accepted:
        raise LaunchRejected(
            428, "disclaimer_required",
            disclaimers=[{"transform": s.id, "text": s.disclaimer} for s in pending],
        )  # fmt: skip
    for spec in pending:
        await disclaimer_ok(db, user, spec, accept=True)
    return bool(reasons) and confirm


def canonical_ref(machine_ref: str) -> str:
    """La única forma en que se guarda y se busca una referencia (F3): las propias llevan el UUID
    en minúsculas y con guiones, así que `custom.ABC…` y `custom.{abc…}` no son filas distintas."""
    machine_id = parse_custom_ref(machine_ref)
    return machine_ref if machine_id is None else f"{CUSTOM_PREFIX}{machine_id}"


async def _check_cap(db: AsyncSession, user: User, graph: Graph, row: GraphTrigger | None) -> None:
    """Activaciones simultáneas: 50 por usuario y 20 por grafo (429 `trigger_limit`). Reactivar
    una propia ya activa no cuenta de más; tomar una que activó otra persona sí cuenta para el
    tope del usuario (F13), no para el del grafo. El cerrojo del usuario dura hasta el `commit`."""
    taking_over = row is not None and row.enabled and row.enabled_by != user.id
    if row is not None and row.enabled and not taking_over:
        return
    await db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
        {"k": f"graph_trigger_cap:{user.id}"},
    )
    mine = await db.scalar(
        select(func.count())
        .select_from(GraphTrigger)
        .where(GraphTrigger.enabled.is_(True), GraphTrigger.enabled_by == user.id)
    )
    here = await db.scalar(
        select(func.count())
        .select_from(GraphTrigger)
        .where(GraphTrigger.enabled.is_(True), GraphTrigger.graph_id == graph.id)
    )
    if (mine or 0) >= caps.MAX_TRIGGERS_PER_USER:
        raise LaunchRejected(429, "trigger_limit", limit=caps.MAX_TRIGGERS_PER_USER, scope="user")
    if not taking_over and (here or 0) >= caps.MAX_TRIGGERS_PER_GRAPH:
        raise LaunchRejected(429, "trigger_limit", limit=caps.MAX_TRIGGERS_PER_GRAPH, scope="graph")


async def _check_rows(db: AsyncSession, graph: Graph) -> None:
    """Filas de un grafo (activas o no): como mucho `MAX_TRIGGER_ROWS_PER_GRAPH` (F3)."""
    rows = await db.scalar(
        select(func.count()).select_from(GraphTrigger).where(GraphTrigger.graph_id == graph.id)
    )
    if (rows or 0) >= caps.MAX_TRIGGER_ROWS_PER_GRAPH:
        raise LaunchRejected(
            429, "trigger_limit", limit=caps.MAX_TRIGGER_ROWS_PER_GRAPH, scope="rows"
        )


async def set_trigger(
    db: AsyncSession,
    *,
    machines: MachineRegistry,
    transforms: TransformRegistry,
    catalog: CatalogService,
    user: User,
    graph: Graph,
    case: Case,
    machine_ref: str,
    enabled: bool,
    confirm: bool = False,
    disclaimers_accepted: bool = False,
    definition_sha256: str | None = None,
) -> tuple[GraphTrigger, MachineEntry | None]:
    """Activa o desactiva; quien llama ya comprobó la escritura en el caso (403).

    `definition_sha256`: la huella de la versión que se revisó (`fingerprint.of`). Al activar, si
    ya no es la actual, `409 machine_changed` (F16): `confirm` valía para otra versión."""
    if len(machine_ref) > MAX_REF or "\x00" in machine_ref:  # Postgres no admite NUL en texto
        raise LaunchRejected(404, "not_found")
    machine_ref = canonical_ref(machine_ref)
    # dos PUT a la vez sobre una fila que aún no existe: se serializan por grafo y referencia
    # (si no, los dos la insertan y uno choca con la clave primaria)
    await db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
        {"k": f"graph_trigger:{graph.id}:{machine_ref}"},
    )
    key = (graph.id, machine_ref)
    row = await db.get(GraphTrigger, key, with_for_update=True, populate_existing=True)
    entry = await machines.get(db, machine_ref)
    if entry is None and (enabled or row is None):
        raise LaunchRejected(404, "not_found")
    now = scope.now()
    if not enabled:
        assert row is not None or entry is not None
        if row is None:
            await _check_rows(db, graph)
            row = GraphTrigger(graph_id=graph.id, machine_ref=machine_ref, enabled=False)
            db.add(row)
        was = row.enabled
        row.enabled, row.disabled_reason, row.updated_at = False, None, now
        record(
            db, actor=user.username, action="trigger.disabled", case_id=case.id,
            target=machine_ref,
            details={"graph_id": str(graph.id), "machine_ref": machine_ref, "reason": "user",
                     "was_enabled": was},
        )  # fmt: skip
        await db.flush()
        return row, entry
    if (problem := await author_problem(db, user, case)) is not None:
        raise LaunchRejected(403, problem)
    assert entry is not None
    current_sha = fingerprint.of(entry)
    if definition_sha256 is not None and definition_sha256 != current_sha:
        raise LaunchRejected(409, "machine_changed", definition_sha256=current_sha)
    await _check_cap(db, user, graph, row)
    confirmed = await _check_enable(
        db, transforms=transforms, catalog=catalog, user=user, entry=entry,
        confirm=confirm, disclaimers_accepted=disclaimers_accepted,
    )  # fmt: skip
    if row is None:
        await _check_rows(db, graph)
        row = GraphTrigger(graph_id=graph.id, machine_ref=machine_ref, enabled=False)
        db.add(row)
    if not row.enabled:  # nuevo o reactivado: empieza en lo más reciente
        row.cursor_seq = await trigger_scan.head_seq(db, graph.id)
    row.enabled, row.enabled_by, row.confirmed = True, user.id, confirmed
    row.definition_sha256 = current_sha
    row.disabled_reason, row.updated_at = None, now
    record(
        db, actor=user.username, action="trigger.enabled", case_id=case.id, target=machine_ref,
        details={"graph_id": str(graph.id), "machine_ref": machine_ref, "confirm": confirm,
                 "cursor_seq": row.cursor_seq},
    )  # fmt: skip
    await db.flush()
    return row, entry


def disable(
    db: AsyncSession, row: GraphTrigger, reason: str, *, user: User | None, case_id: uuid.UUID
) -> None:
    """El barrido la desactiva (`access_lost`, `machine_missing`), lo audita y avisa."""
    assert reason in DISABLED_REASONS
    row.enabled, row.disabled_reason, row.updated_at = False, reason, scope.now()
    record(
        db, actor=user.username if user is not None else "system", actor_kind="machine",
        action="trigger.disabled", case_id=case_id, target=row.machine_ref,
        details={"graph_id": str(row.graph_id), "machine_ref": row.machine_ref,
                 "reason": reason},
    )  # fmt: skip
    notify(db, row, "trigger_disabled", case_id, reason=reason)


def notify(
    db: AsyncSession, row: GraphTrigger, kind: str, case_id: uuid.UUID, **extra: Any
) -> None:
    """Aviso en la aplicación a quien lo activó: solo ids, recuentos y motivos. Lleva el caso para
    que la interfaz pueda enlazar al grafo (`/cases/:caseId/graphs/:graphId`)."""
    if row.enabled_by is None:
        return
    payload = {
        "case_id": str(case_id),
        "graph_id": str(row.graph_id),
        "machine_ref": row.machine_ref,
        **extra,
    }
    db.add(Notification(user_id=row.enabled_by, kind=kind, payload=payload))


def row_out(
    row: GraphTrigger, entry: MachineEntry | None, username: str | None, *, globally_on: bool
) -> dict[str, Any]:
    defn = entry.defn if entry is not None else None
    return {
        "machine_ref": row.machine_ref,
        "display_name": entry.display_name if entry is not None else row.machine_ref,
        "enabled": row.enabled,
        "enabled_by": (
            {"id": str(row.enabled_by), "username": username} if row.enabled_by else None
        ),
        "confirmed": row.confirmed,
        "disabled_reason": row.disabled_reason,
        "cursor_seq": row.cursor_seq,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        "triggers": [
            {"when": t.when, "run": t.run, "limit": t.limit}
            for t in (defn.triggers if defn is not None else ())
        ],
        "definition_sha256": fingerprint.of(entry),
        "globally_disabled": not globally_on,
    }


async def list_rows(db: AsyncSession, graph_id: uuid.UUID) -> list[GraphTrigger]:
    rows = await db.scalars(
        select(GraphTrigger)
        .where(GraphTrigger.graph_id == graph_id)
        .order_by(GraphTrigger.machine_ref)
        .limit(caps.MAX_TRIGGER_ROWS_PER_GRAPH)
    )
    return list(rows.all())
