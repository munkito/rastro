"""Solicitudes del agente (F7; F7-PLAN §1.4; docs/api/F7.md §2).

Ciclo: `pending` → `approved` | `rejected` | `expired` | `failed` | `cancelled`.

- **Proponer** (`propose_transform`, `propose_machine`; las llama el MCP dentro de
  `agent_actor`): permisos del usuario en cada llamada, comprobación en seco sin gastar nada y
  parámetros congelados. Si no pide aprobación, nace `approved` (`auto`) y la ejecución se crea en
  la misma transacción; si la pide, queda `pending` con su aviso y los topes de pendientes.
- **Decidir** (`approve`, `reject`; solo desde la web, con la sesión del dueño): la fila se
  bloquea (`FOR UPDATE`) y se reclama antes de ejecutar, así que dos aprobaciones a la vez dan
  una sola ejecución. Al aprobar se vuelve a comprobar todo; si algo falla, queda `failed`.
- **Caducar** (perezoso al leer y en `agent_tick`) y **cancelar** al revocar el token.

Nada confirma la transacción: lo hace quien llama (y después `requests_run.dispatch`).
"""

import unicodedata
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import HTTPException
from redis.asyncio import Redis
from sqlalchemy import Select, case, func, or_, select, text, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.agents import notify
from rastro_api.core.agents.limits import MAX_ENTITIES_PER_PROPOSAL, MAX_PENDING_PER_USER
from rastro_api.core.agents.principal import Principal, ScopeInsufficient
from rastro_api.core.agents.requests_run import (
    Outcome,
    RequestError,
    RunDeps,
    precheck_machine,
    precheck_transform,
    start_machine,
    start_transform,
)
from rastro_api.core.audit.context import current_agent
from rastro_api.core.audit.log import record
from rastro_api.core.cases.access import ensure_can_write, load_graph
from rastro_api.core.machines.perms import can_write
from rastro_api.db.agent_models import AgentRequest, AgentToken
from rastro_api.db.models import Case, Graph, User
from rastro_api.settings import get_settings

__all__ = ["Outcome", "Proposal", "RequestError", "RunDeps"]

Proposal = Outcome
REASON_MAX = 500
EXPIRE_BATCH = 500


def _now() -> datetime:
    return datetime.now(UTC)


def _clean_reason(reason: str | None) -> str | None:
    """El motivo del agente, sin caracteres de control (salvo saltos y tabuladores) y cortado."""
    if not reason:
        return None
    keep = "".join(c for c in reason if c in "\n\t" or unicodedata.category(c)[0] != "C")
    return keep[:REASON_MAX] or None


def _parse(raw: uuid.UUID | str) -> uuid.UUID:
    try:
        return raw if isinstance(raw, uuid.UUID) else uuid.UUID(str(raw))
    except ValueError:
        raise RequestError(404, "not_found") from None


def agent_allowed(case: Case) -> bool:
    """El caso deja entrar al agente (interruptor `agent_access`, pregunta Q2)."""
    return bool(case.agent_access)


async def _target(db: AsyncSession, p: Principal, graph_id: str) -> tuple[Graph, Case]:
    """Grafo y caso donde escribe la propuesta, con los permisos del usuario de este momento."""
    try:
        p.require_write()
    except ScopeInsufficient:
        raise RequestError(403, "scope_insufficient") from None
    try:
        graph, role = await load_graph(db, p.user, str(graph_id))
    except HTTPException:
        raise RequestError(404, "not_found") from None
    case_ = await db.get(Case, graph.case_id)
    if case_ is None:
        raise RequestError(404, "not_found")
    if not agent_allowed(case_):
        raise RequestError(403, "agent_access_disabled")
    try:
        ensure_can_write(p.user, role)
    except HTTPException:
        raise RequestError(403, "forbidden") from None
    if case_.purged_at is not None:  # purgado por retención (F8-03)
        raise RequestError(409, "case_purged")
    if case_.status != "open":
        raise RequestError(409, "case_closed")
    return graph, case_


def _count(entity_ids: list[str]) -> None:
    if not 1 <= len(set(entity_ids)) <= MAX_ENTITIES_PER_PROPOSAL:
        raise RequestError(422, "invalid_entity_count", limit=MAX_ENTITIES_PER_PROPOSAL)


async def _pending_caps(db: AsyncSession, token: AgentToken) -> None:
    """5 pendientes por token y 20 por usuario. El cerrojo del usuario dura hasta el `commit`:
    dos propuestas a la vez no se cuelan las dos por el último hueco."""
    await db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
        {"k": f"agent_requests:{token.user_id}"},
    )
    live = (AgentRequest.status == "pending", AgentRequest.expires_at > _now())
    for column, value, cap in (
        (AgentRequest.token_id, token.id, get_settings().agent_max_pending),
        (AgentRequest.user_id, token.user_id, MAX_PENDING_PER_USER),
    ):
        n = await db.scalar(
            select(func.count()).select_from(AgentRequest).where(column == value, *live)
        )
        if (n or 0) >= cap:
            raise RequestError(429, "too_many_pending_requests", limit=cap)


def _new(
    p: Principal, graph: Graph, kind: str, params: dict[str, Any], reasons: list[str],
    reason: str | None,
) -> AgentRequest:  # fmt: skip
    now = _now()
    ttl = timedelta(minutes=get_settings().agent_request_ttl_minutes)
    return AgentRequest(
        id=uuid.uuid4(), token_id=p.token.id, user_id=p.user.id, graph_id=graph.id,
        case_id=graph.case_id, kind=kind, params=params, reasons=reasons,
        reason_text=_clean_reason(reason), status="pending", auto=False,
        created_at=now, expires_at=now + ttl,
    )  # fmt: skip


def _audit_created(db: AsyncSession, p: Principal, req: AgentRequest) -> None:
    what = req.params.get("transform_id") or req.params.get("machine_ref")
    record(
        db, actor=p.user.username, action="agent.request_created", case_id=req.case_id,
        target=str(req.id),
        details={"request_id": str(req.id), "kind": req.kind, "ref": what,
                 "graph_id": str(req.graph_id), "entity_count": len(req.params["entity_ids"]),
                 "reasons": list(req.reasons), "auto": req.auto, "status": req.status},
    )  # fmt: skip


async def _not_purged(db: AsyncSession, req: AgentRequest) -> None:
    """Vuelve a mirar `purged_at` con el grafo y el caso bloqueados en compartido, en el orden de
    la purga (grafo y después caso): si no, una propuesta que leyó el caso antes de que la purga
    confirmara quedaba pendiente, con su texto libre, en el caso purgado (pista 28 del escaneo)."""
    await db.execute(select(Graph.id).where(Graph.id == req.graph_id).with_for_update(read=True))
    purged = await db.scalar(
        select(Case.purged_at).where(Case.id == req.case_id).with_for_update(read=True)
    )
    if purged is not None:
        raise RequestError(409, "case_purged")


async def _keep_pending(db: AsyncSession, p: Principal, req: AgentRequest) -> Outcome:
    await _pending_caps(db, p.token)
    await _not_purged(db, req)
    db.add(req)
    await db.flush()
    notify.created(db, req, p.token.name)
    _audit_created(db, p, req)
    await db.flush()
    return Outcome(req)


async def propose_transform(
    db: AsyncSession,
    redis: Redis,
    deps: RunDeps,
    p: Principal,
    *,
    graph_id: str,
    transform_id: str,
    entity_ids: list[str],
    limit: int = 12,
    settings: dict[str, Any] | None = None,
    reason: str | None = None,
) -> Outcome:
    """`run_transform` del MCP. `pending` con aviso, o `approved` (`auto`) con su ejecución."""
    graph, case_ = await _target(db, p, graph_id)
    _count(entity_ids)
    params, reasons = await precheck_transform(
        db, redis, deps, p.user, graph, case_, transform_id=transform_id,
        entity_ids=entity_ids, limit=limit, settings=dict(settings or {}),
    )  # fmt: skip
    req = _new(p, graph, "transform", params, reasons, reason)
    if reasons:
        return await _keep_pending(db, p, req)
    await _not_purged(db, req)
    req.status, req.auto, req.decided_at = "approved", True, req.created_at
    agent = current_agent()
    jobs = await start_transform(
        db, redis, deps, req, p.user, graph, case_, p.token,
        tool=agent.tool if agent else "run_transform",
    )  # fmt: skip
    db.add(req)
    _audit_created(db, p, req)
    await db.flush()
    return Outcome(req, jobs)


async def propose_machine(
    db: AsyncSession,
    redis: Redis,
    deps: RunDeps,
    p: Principal,
    *,
    graph_id: str,
    machine_ref: str,
    entity_ids: list[str],
    reason: str | None = None,
) -> Outcome:
    """`run_machine` del MCP: siempre `pending` (motivo `machine`)."""
    graph, case_ = await _target(db, p, graph_id)
    _count(entity_ids)
    params, _ = await precheck_machine(
        db, deps, p.user, graph, case_, machine_ref=machine_ref, entity_ids=entity_ids
    )
    return await _keep_pending(db, p, _new(p, graph, "machine", params, ["machine"], reason))


async def _finish(
    db: AsyncSession, req: AgentRequest, status: str, *, actor: str, actor_kind: str,
    action: str, decided_by: uuid.UUID | None = None, error_code: str | None = None,
) -> None:  # fmt: skip
    """Cierra la solicitud, lo audita y resuelve su aviso."""
    req.status, req.decided_at = status, _now()
    if decided_by is not None:
        req.decided_by = decided_by
    req.error_code = error_code
    details: dict[str, Any] = {"request_id": str(req.id), "kind": req.kind}
    if error_code:
        details["error_code"] = error_code
    record(db, actor=actor, actor_kind=actor_kind, action=action, case_id=req.case_id,
           target=str(req.id), details=details)  # fmt: skip
    await notify.resolved(db, req.user_id, [req.id], req.status)
    await db.flush()


async def _expire_if_due(db: AsyncSession, req: AgentRequest) -> None:
    if req.status == "pending" and req.expires_at <= _now():
        await _finish(db, req, "expired", actor="system", actor_kind="system",
                      action="agent.request_expired")  # fmt: skip


async def _one(stmt: Select[AgentRequest], db: AsyncSession) -> AgentRequest:
    req = await db.scalar(stmt)
    if req is None:
        raise RequestError(404, "not_found")
    await _expire_if_due(db, req)
    return req


async def get_for_token(
    db: AsyncSession, token_id: uuid.UUID, request_id: uuid.UUID | str
) -> AgentRequest:
    """La solicitud si la creó este token (`get_agent_request`); si no, `not_found`. Puede
    caducarla al leer: quien llama confirma."""
    stmt = select(AgentRequest).where(
        AgentRequest.id == _parse(request_id), AgentRequest.token_id == token_id
    )
    return await _one(stmt, db)


async def get_for_user(
    db: AsyncSession, user_id: uuid.UUID, request_id: uuid.UUID | str, *, lock: bool = False
) -> AgentRequest:
    """La solicitud si es de este usuario (también para un `admin`); si no, `not_found`."""
    stmt = select(AgentRequest).where(
        AgentRequest.id == _parse(request_id), AgentRequest.user_id == user_id
    )
    return await _one(stmt.with_for_update() if lock else stmt, db)


async def list_for_user(
    db: AsyncSession, user_id: uuid.UUID, *, status: str | None, limit: int,
    before: uuid.UUID | str | None = None,
) -> tuple[list[AgentRequest], int]:  # fmt: skip
    """Pendientes primero y luego de la más nueva a la más vieja; y cuántas siguen pendientes."""
    await expire_due(db, user_id=user_id)
    rank = case((AgentRequest.status == "pending", 0), else_=1)
    stmt = select(AgentRequest).where(AgentRequest.user_id == user_id)
    if status is not None:
        stmt = stmt.where(AgentRequest.status == status)
    if before is not None:
        ref = await db.get(AgentRequest, _parse(before))
        if ref is None or ref.user_id != user_id:
            raise RequestError(422, "invalid_before")
        ref_rank = 0 if ref.status == "pending" else 1
        key = tuple_(AgentRequest.created_at, AgentRequest.id)
        stmt = stmt.where(
            or_(rank > ref_rank, (rank == ref_rank) & (key < tuple_(ref.created_at, ref.id)))
        )
    stmt = stmt.order_by(rank, AgentRequest.created_at.desc(), AgentRequest.id.desc())
    items = list((await db.scalars(stmt.limit(limit))).all())
    pending = await db.scalar(
        select(func.count()).select_from(AgentRequest)
        .where(AgentRequest.user_id == user_id, AgentRequest.status == "pending")
    )  # fmt: skip
    return items, int(pending or 0)


def _not_pending(req: AgentRequest) -> None:
    if req.status != "pending":
        raise RequestError(409, "request_not_pending", status=req.status)


async def _recheck(
    db: AsyncSession, req: AgentRequest, user: User
) -> tuple[Graph, Case, AgentToken]:
    token = await db.get(AgentToken, req.token_id)
    graph, case_ = await db.get(Graph, req.graph_id), await db.get(Case, req.case_id)
    if token is None or graph is None or case_ is None:
        raise RequestError(404, "not_found")
    if token.revoked_at is not None or token.expires_at <= _now():
        raise RequestError(409, "token_inactive")
    if not agent_allowed(case_):
        raise RequestError(403, "agent_access_disabled")
    if not await can_write(db, user, case_):
        raise RequestError(403, "forbidden")
    if case_.status != "open":
        raise RequestError(409, "case_closed")
    return graph, case_, token


async def approve(
    db: AsyncSession, redis: Redis, deps: RunDeps, user: User, request_id: uuid.UUID | str
) -> Outcome:
    """Aprueba (solo el dueño, desde la web). `approved` con la ejecución, o `failed` con el
    código. `RequestError` 404 si no es suya; 409 `request_not_pending` si ya no está pendiente."""
    req = await get_for_user(db, user.id, request_id, lock=True)
    _not_pending(req)
    # se reclama antes de ejecutar: si algo confirma a mitad, otra aprobación verá `approved`
    req.status, req.decided_by, req.decided_at = "approved", user.id, _now()
    record(db, actor=user.username, action="agent.request_approved", case_id=req.case_id,
           target=str(req.id), details={"request_id": str(req.id), "kind": req.kind})  # fmt: skip
    await db.flush()
    out = Outcome(req)
    try:
        graph, case_, token = await _recheck(db, req, user)
        if req.kind == "transform":
            out.job_ids = await start_transform(
                db, redis, deps, req, user, graph, case_, token, approved_by=user.username
            )
        else:
            out.machine_run_id = await start_machine(
                db, deps, req, user, graph, case_, token, approved_by=user.username
            )
    except RequestError as exc:
        await _finish(db, req, "failed", actor=user.username, actor_kind="user",
                      action="agent.request_failed", error_code=exc.code)  # fmt: skip
        return out
    await notify.resolved(db, req.user_id, [req.id], "approved")
    await db.flush()
    return out


async def reject(db: AsyncSession, user: User, request_id: uuid.UUID | str) -> AgentRequest:
    req = await get_for_user(db, user.id, request_id, lock=True)
    _not_pending(req)
    await _finish(db, req, "rejected", actor=user.username, actor_kind="user",
                  action="agent.request_rejected", decided_by=user.id)  # fmt: skip
    return req


async def expire_due(db: AsyncSession, *, user_id: uuid.UUID | None = None) -> int:
    """Caduca las pendientes vencidas (como mucho `EXPIRE_BATCH`). Devuelve cuántas."""
    stmt = select(AgentRequest).where(
        AgentRequest.status == "pending", AgentRequest.expires_at <= _now()
    )
    if user_id is not None:
        stmt = stmt.where(AgentRequest.user_id == user_id)
    due = (await db.scalars(stmt.limit(EXPIRE_BATCH).with_for_update(skip_locked=True))).all()
    for req in due:
        await _expire_if_due(db, req)
    return len(due)


async def cancel_pending(
    db: AsyncSession, token_id: uuid.UUID, *, actor: str, actor_kind: str = "user"
) -> int:
    """Revocar el token cancela sus pendientes (F7-02): `cancelled`, `token_revoked`."""
    due = (
        await db.scalars(
            select(AgentRequest)
            .where(AgentRequest.token_id == token_id, AgentRequest.status == "pending")
            .with_for_update()
        )
    ).all()
    for req in due:
        await _finish(db, req, "cancelled", actor=actor, actor_kind=actor_kind,
                      action="agent.request_cancelled", error_code="token_revoked")  # fmt: skip
    return len(due)
