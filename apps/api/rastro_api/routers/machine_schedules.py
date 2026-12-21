"""Programaciones de machines por grafo (F5-18; docs/api/F5.md §5). La lógica está en
`core/machines/schedule.py`; el barrido que las dispara, en `rastro_worker/schedule_tick.py`.

Ver exige poder ver el grafo. Crear exige escritura en el caso; editar y borrar, ser su autor o
`admin` (editar, además, escritura). Corre siempre como su autor.
"""

import uuid
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.audit.log import record
from rastro_api.core.auth.deps import DB, CurrentUser
from rastro_api.core.cases.access import ensure_can_write, load_case, load_graph, parse_id
from rastro_api.core.machines import caps, fingerprint
from rastro_api.core.machines.launch import LaunchRejected
from rastro_api.core.machines.schedule import (
    MAX_PER_GRAPH,
    check_tz,
    confirm_check,
    input_ids,
    machine_for,
    parse_cron,
    schedule_out,
)
from rastro_api.core.machines.views import usernames
from rastro_api.core.transforms.runs import legal_basis_ok
from rastro_api.db.machine_models import MachineSchedule
from rastro_api.db.models import Case, Graph, User
from rastro_api.db.notification_models import NotificationWebhook
from rastro_sdk.machines.cron import next_fire

router = APIRouter(tags=["machines"])

Ref = Annotated[str, Field(min_length=1, max_length=100)]
Cron = Annotated[str, Field(min_length=1, max_length=100)]
Tz = Annotated[str, Field(min_length=1, max_length=64)]
Ids = Annotated[list[str], Field(max_length=10_000)]
WebhookId = Annotated[str, Field(max_length=64)]
Sha = Annotated[str, Field(min_length=1, max_length=64)]


class ScheduleIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    machine_ref: Ref
    cron: Cron
    tz: Tz = "UTC"
    entity_ids: Ids
    enabled: bool = True
    confirm: bool = False
    webhook_id: WebhookId | None = None
    disclaimers_accepted: bool = False
    definition_sha256: Sha | None = None  # la versión que se revisó (detalle de la machine)


class SchedulePatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    machine_ref: Ref | None = None
    cron: Cron | None = None
    tz: Tz | None = None
    entity_ids: Ids | None = None
    enabled: bool | None = None
    confirm: bool = False
    webhook_id: WebhookId | None = None
    disclaimers_accepted: bool = False
    definition_sha256: Sha | None = None


def _now() -> datetime:
    return datetime.now(UTC)


async def _view(request: Request, db: AsyncSession, s: MachineSchedule) -> dict[str, Any]:
    names = await usernames(db, {s.created_by})
    entry = await request.app.state.machines.get(db, s.machine_ref)
    return schedule_out(
        s, username=names.get(s.created_by),
        display_name=entry.display_name if entry else None, now=_now(),
    )  # fmt: skip


async def _webhook(db: AsyncSession, raw: str | None) -> uuid.UUID | None:
    if raw is None:
        return None
    try:
        wid = uuid.UUID(raw)
    except ValueError:
        raise LaunchRejected(422, "webhook_not_found") from None
    if await db.get(NotificationWebhook, wid) is None:
        raise LaunchRejected(422, "webhook_not_found")
    return wid


async def _check(
    request: Request, db: AsyncSession, *, graph: Graph, case: Case, author: User,
    requester: User, machine_ref: str, cron: str, tz: str, entity_ids: list[str],
    webhook_id: str | None, enabled: bool, confirm: bool, disclaimers_accepted: bool,
    keep: list[uuid.UUID] | None = None, definition_sha256: str | None = None,
) -> tuple[list[uuid.UUID], uuid.UUID | None, datetime | None]:  # fmt: skip
    """Comprueba en el orden del contrato. Devuelve entradas, webhook y próxima ejecución.

    `keep`: desactivar sin cambiar la machine ni las entradas no las vuelve a comprobar (así se
    puede apagar una programación cuya machine ya no existe).
    `definition_sha256`: la huella revisada; si ya no es la actual, `409 machine_changed`."""
    st = request.app.state
    if enabled and not legal_basis_ok(case):
        raise LaunchRejected(403, "legal_basis_required")
    entry = None
    if keep is None or enabled:
        entry = await machine_for(db, st.machines, st.transforms, st.catalog, machine_ref)
    spec = parse_cron(cron)
    check_tz(tz)
    if entry is None:
        ids = list(keep or [])
    else:
        assert entry.defn is not None
        if definition_sha256 is not None and definition_sha256 != (sha := fingerprint.of(entry)):
            raise LaunchRejected(409, "machine_changed", definition_sha256=sha)
        ids = await input_ids(db, st.catalog, graph, entry.defn.inputs, entity_ids)
    wid = await _webhook(db, webhook_id)
    if enabled and entry is not None:
        await confirm_check(
            db, entry, st.transforms, author=author, requester=requester, confirm=confirm,
            disclaimers_accepted=disclaimers_accepted,
        )  # fmt: skip
    return ids, wid, next_fire(spec, _now(), tz) if enabled else None


async def _check_user_cap(db: AsyncSession, user: User) -> None:
    """Programaciones activas por usuario (429 `schedule_limit`), sumando todos sus grafos. El
    cerrojo del usuario dura hasta el `commit`, así que altas simultáneas no lo rebasan."""
    await db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
        {"k": f"machine_schedule_cap:{user.id}"},
    )
    mine = await db.scalar(
        select(func.count())
        .select_from(MachineSchedule)
        .where(MachineSchedule.enabled.is_(True), MachineSchedule.created_by == user.id)
    )
    if int(mine or 0) >= caps.MAX_SCHEDULES_PER_USER:
        raise LaunchRejected(429, "schedule_limit", limit=caps.MAX_SCHEDULES_PER_USER)


def _rejected(exc: LaunchRejected) -> JSONResponse:
    return JSONResponse(exc.body(), status_code=exc.status)


def _audit(user: User, case_id: uuid.UUID, action: str, s: MachineSchedule, **extra: Any) -> Any:
    return {
        "actor": user.username, "action": action, "case_id": case_id, "target": s.machine_ref,
        "details": {"schedule_id": str(s.id), "graph_id": str(s.graph_id), **extra},
    }  # fmt: skip


@router.get("/api/graphs/{graph_id}/schedules")
async def list_schedules(
    graph_id: str, request: Request, user: CurrentUser, db: DB
) -> list[dict[str, Any]]:
    graph, _ = await load_graph(db, user, graph_id)
    rows = await db.scalars(
        select(MachineSchedule)
        .where(MachineSchedule.graph_id == graph.id)
        .order_by(MachineSchedule.created_at, MachineSchedule.id)
    )
    return [await _view(request, db, s) for s in rows.all()]


@router.post("/api/graphs/{graph_id}/schedules", status_code=201)
async def create_schedule(
    graph_id: str, body: ScheduleIn, request: Request, user: CurrentUser, db: DB
) -> Any:
    graph, role = await load_graph(db, user, graph_id)
    ensure_can_write(user, role)
    case, _ = await load_case(db, user, str(graph.case_id))
    try:
        ids, wid, nxt = await _check(
            request, db, graph=graph, case=case, author=user, requester=user,
            machine_ref=body.machine_ref, cron=body.cron, tz=body.tz, entity_ids=body.entity_ids,
            webhook_id=body.webhook_id, enabled=body.enabled, confirm=body.confirm,
            disclaimers_accepted=body.disclaimers_accepted,
            definition_sha256=body.definition_sha256,
        )  # fmt: skip
        if body.enabled:
            await _check_user_cap(db, user)
    except LaunchRejected as exc:
        return _rejected(exc)
    # altas simultáneas en un grafo: se serializan para que el recuento del tope sea exacto
    await db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
        {"k": f"machine_schedules:{graph.id}"},
    )
    count = await db.scalar(
        select(func.count())
        .select_from(MachineSchedule)
        .where(MachineSchedule.graph_id == graph.id)
    )
    if int(count or 0) >= MAX_PER_GRAPH:
        return JSONResponse({"detail": "quota_exceeded", "info": str(MAX_PER_GRAPH)}, 409)
    now, s_ref = _now(), body.machine_ref
    s = MachineSchedule(
        id=uuid.uuid4(), graph_id=graph.id, machine_ref=body.machine_ref, cron=body.cron,
        tz=body.tz, input_entity_ids=ids, enabled=body.enabled,
        confirmed=body.confirm and body.enabled, webhook_id=wid, next_run_at=nxt,
        definition_sha256=fingerprint.of(await request.app.state.machines.get(db, s_ref)),
        created_by=user.id, created_at=now, updated_at=now,
    )  # fmt: skip
    db.add(s)
    record(db, **_audit(
        user, case.id, "schedule.created", s, cron=s.cron, tz=s.tz, enabled=s.enabled,
        confirmed=s.confirmed, inputs=len(ids), webhook_id=str(wid) if wid else None,
    ))  # fmt: skip
    await db.commit()
    return await _view(request, db, s)


async def _load(db: AsyncSession, user: User, schedule_id: str) -> tuple[MachineSchedule, Graph]:
    s = await db.get(MachineSchedule, parse_id(schedule_id))
    if s is None:
        raise HTTPException(404, "not_found")
    graph, _ = await load_graph(db, user, str(s.graph_id))  # 404 si no puede ver el caso
    return s, graph


def _ensure_owner(user: User, s: MachineSchedule) -> None:
    if user.role != "admin" and s.created_by != user.id:
        raise HTTPException(403, "forbidden")


@router.get("/api/schedules/{schedule_id}")
async def get_schedule(schedule_id: str, request: Request, user: CurrentUser, db: DB) -> Any:
    s, _ = await _load(db, user, schedule_id)
    return await _view(request, db, s)


@router.patch("/api/schedules/{schedule_id}")
async def update_schedule(
    schedule_id: str, body: SchedulePatch, request: Request, user: CurrentUser, db: DB
) -> Any:
    s, graph = await _load(db, user, schedule_id)
    _ensure_owner(user, s)
    _, role = await load_graph(db, user, str(graph.id))
    ensure_can_write(user, role)
    case, _ = await load_case(db, user, str(graph.case_id))
    sent = body.model_fields_set
    ref = body.machine_ref or s.machine_ref
    enabled = s.enabled if body.enabled is None else body.enabled
    # se vuelve a confirmar al activar, al cambiar la machine (F5-PLAN §1.5) o si su definición
    # cambió desde la confirmada (huella; una fila sin huella adopta la actual)
    fp = fingerprint.of(await request.app.state.machines.get(db, ref)) if enabled else None
    stale = fp is not None and s.definition_sha256 not in (None, fp)
    reconfirm = enabled and (not s.enabled or ref != s.machine_ref or not s.confirmed or stale)
    author = await db.get(User, s.created_by)
    assert author is not None
    try:
        ids, wid, nxt = await _check(
            request, db, graph=graph, case=case, author=author, requester=user,
            machine_ref=ref, cron=body.cron or s.cron, tz=body.tz or s.tz,
            entity_ids=body.entity_ids if body.entity_ids is not None
            else [str(i) for i in s.input_entity_ids],
            webhook_id=body.webhook_id if "webhook_id" in sent
            else (str(s.webhook_id) if s.webhook_id else None),
            enabled=enabled, confirm=body.confirm or not reconfirm,
            disclaimers_accepted=body.disclaimers_accepted,
            keep=None if {"machine_ref", "entity_ids"} & sent else list(s.input_entity_ids),
            definition_sha256=body.definition_sha256,
        )  # fmt: skip
        if enabled and not s.enabled:  # reactivar cuenta como alta
            await _check_user_cap(db, author)
    except LaunchRejected as exc:
        return _rejected(exc)
    changed = sorted(k for k in sent if k not in ("confirm", "disclaimers_accepted"))
    timing = body.cron is not None or body.tz is not None or (enabled and not s.enabled)
    s.machine_ref, s.cron, s.tz = ref, body.cron or s.cron, body.tz or s.tz
    s.input_entity_ids, s.webhook_id = ids, wid
    if reconfirm:
        s.confirmed = body.confirm
    if fp is not None and (reconfirm or s.definition_sha256 is None):
        s.definition_sha256 = fp
    if not enabled:
        s.next_run_at = s.retry_until = None
    elif timing or s.next_run_at is None:
        s.next_run_at, s.retry_until = nxt, None
    if enabled:
        s.stopped_reason = None
    s.enabled, s.updated_at = enabled, _now()
    record(db, **_audit(user, case.id, "schedule.updated", s, changed=changed, enabled=enabled))
    await db.commit()
    return await _view(request, db, s)


@router.delete("/api/schedules/{schedule_id}", status_code=204)
async def delete_schedule(schedule_id: str, user: CurrentUser, db: DB) -> Response:
    s, graph = await _load(db, user, schedule_id)
    _ensure_owner(user, s)
    record(db, **_audit(user, graph.case_id, "schedule.deleted", s))
    await db.delete(s)
    await db.commit()
    return Response(status_code=204)
