"""Cómo se enseña una solicitud del agente (F7): a la persona en la web (docs/api/F7.md §2.1) y
al agente en `get_agent_request` (docs/api/F7-mcp.md §4.8). Nunca el hash del token."""

import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.agents import requests
from rastro_api.db.agent_models import AgentRequest, AgentToken
from rastro_api.db.graph_models import Entity
from rastro_api.db.machine_models import MachineRun
from rastro_api.db.models import CaseMember, Graph, User
from rastro_api.db.transform_models import TransformJob, TransformRun

RETRY_AFTER_SECONDS = 5


def _iso(value: Any) -> str | None:
    return value.isoformat() if value is not None else None


async def _tokens(db: AsyncSession, ids: set[uuid.UUID]) -> dict[uuid.UUID, AgentToken]:
    if not ids:
        return {}
    rows = await db.scalars(select(AgentToken).where(AgentToken.id.in_(ids)))
    return {t.id: t for t in rows.all()}


async def _graph_names(db: AsyncSession, ids: set[uuid.UUID]) -> dict[uuid.UUID, str]:
    if not ids:
        return {}
    rows = await db.execute(select(Graph.id, Graph.name).where(Graph.id.in_(ids)))
    return {i: n for i, n in rows.all()}


async def _readable_cases(db: AsyncSession, user: User, ids: set[uuid.UUID]) -> set[uuid.UUID]:
    """Los casos que `user` puede ver ahora (miembro, o `admin` como en `load_case`); F8: la
    solicitud sobrevive a la baja del caso, lo vivo del grafo no."""
    if user.role == "admin" or not ids:
        return set(ids)
    rows = await db.scalars(
        select(CaseMember.case_id).where(CaseMember.user_id == user.id, CaseMember.case_id.in_(ids))
    )
    return set(rows.all())


def _steps(p: dict[str, Any]) -> list[dict[str, Any]]:
    names = p.get("transform_names", {})
    return [
        {"id": s["path"], "ref": s["transform"], "reasons": s["reasons"],
         "name": names.get(s["transform"], s["transform"])}
        for s in p.get("confirm_steps", [])
    ]  # fmt: skip


def _base(
    req: AgentRequest, token: AgentToken | None, graph_name: str | None, *, access: bool
) -> dict[str, Any]:
    p = req.params
    out: dict[str, Any] = {
        "id": str(req.id), "kind": req.kind, "status": req.status, "auto": req.auto,
        "transform_name": p.get("display_name"),
        "graph_name": graph_name if access else None, "access_lost": not access,
        "token": {"id": str(token.id), "name": token.name, "prefix": token.prefix}
        if token else None,
        "case_id": str(req.case_id), "graph_id": str(req.graph_id),
        "transform": None, "machine": None,
        "entity_count": len(p.get("entity_ids", [])),
        "reasons": list(req.reasons), "reason_text": req.reason_text,
        "expires_at": _iso(req.expires_at), "created_at": _iso(req.created_at),
        "decided_by": str(req.decided_by) if req.decided_by else None,
        "decided_at": _iso(req.decided_at),
        "run_id": str(req.run_id) if req.run_id else None,
        "machine_run_id": str(req.machine_run_id) if req.machine_run_id else None,
        "error_code": req.error_code,
    }  # fmt: skip
    if req.kind == "transform":
        out["transform"] = {"id": p["transform_id"], "version": p["version"],
                            "display_name": p.get("display_name")}  # fmt: skip
        out["settings"], out["limit"] = p.get("settings", {}), p.get("limit")
        d = p.get("disclaimer")
        out["disclaimer"] = {"id": d["sha256"], "text": d["text"]} if d else None
    else:
        out["machine"] = {"ref": p["machine_ref"], "display_name": p.get("display_name"),
                          "definition_sha256": p["definition_sha256"]}  # fmt: skip
        out["confirm_steps"] = _steps(p)
        out["disclaimers"] = [{"id": d["transform"], "text": d["text"]}
                              for d in p.get("disclaimers", [])]  # fmt: skip
    return out


async def summaries(db: AsyncSession, user: User, reqs: list[AgentRequest]) -> list[dict[str, Any]]:
    """Para la lista: sin entidades, solo `entity_count`. Sin acceso actual al caso (F8), sin
    nombre del grafo y con `access_lost`."""
    toks = await _tokens(db, {r.token_id for r in reqs})
    names = await _graph_names(db, {r.graph_id for r in reqs})
    ok = await _readable_cases(db, user, {r.case_id for r in reqs})
    return [
        _base(r, toks.get(r.token_id), names.get(r.graph_id), access=r.case_id in ok) for r in reqs
    ]


async def detail(db: AsyncSession, user: User, req: AgentRequest) -> dict[str, Any]:
    """Completa, con las entidades y su valor actual (lo que se ejecutará de verdad). Si el
    usuario ya no ve el caso (F8) se devuelve la solicitud sin nombre del grafo ni entidades
    (`entities: []`, `access_lost: true`): nunca lo vivo de un grafo ajeno."""
    toks = await _tokens(db, {req.token_id})
    names = await _graph_names(db, {req.graph_id})
    access = req.case_id in await _readable_cases(db, user, {req.case_id})
    out = _base(req, toks.get(req.token_id), names.get(req.graph_id), access=access)
    if not access:
        out["entities"] = []
        return out
    ids = [uuid.UUID(i) for i in req.params.get("entity_ids", [])]
    rows = await db.execute(
        select(Entity.id, Entity.type_id, Entity.value).where(
            Entity.graph_id == req.graph_id, Entity.id.in_(ids)
        )
    )
    found = {i: (t, v) for i, t, v in rows.all()}
    out["entities"] = [
        {"id": str(i), "type_id": found[i][0], "value": found[i][1]}
        if i in found else {"id": str(i), "type_id": None, "value": None, "missing": True}
        for i in ids
    ]  # fmt: skip
    return out


async def _run(db: AsyncSession, run_id: uuid.UUID) -> dict[str, Any] | None:
    run = await db.get(TransformRun, run_id)
    if run is None:
        return None
    new = await db.scalar(
        select(func.coalesce(func.sum(TransformJob.results), 0)).where(
            TransformJob.run_id == run_id
        )
    )
    return {"id": str(run.id), "status": run.status, "finished": run.finished,
            "failed": run.failed, "new_entities": int(new or 0)}  # fmt: skip


async def _machine_run(db: AsyncSession, run_id: uuid.UUID) -> dict[str, Any] | None:
    run = await db.get(MachineRun, run_id)
    if run is None:
        return None
    return {"id": str(run.id), "status": run.status, "step_index": run.step_index,
            "waiting_user": run.status == "waiting_user"}  # fmt: skip


async def agent_status(
    db: AsyncSession, token_id: uuid.UUID, request_id: uuid.UUID | str
) -> dict[str, Any]:
    """`get_agent_request` (F7-mcp §4.8): solo las de este token (`RequestError` `not_found`).
    Puede caducarla al leer: quien llama confirma."""
    req = await requests.get_for_token(db, token_id, request_id)
    out: dict[str, Any] = {
        "request_id": str(req.id), "kind": req.kind, "status": req.status,
        "error_code": req.error_code, "expires_at": _iso(req.expires_at),
        "decided_at": _iso(req.decided_at), "retry_after_seconds": RETRY_AFTER_SECONDS,
    }  # fmt: skip
    if req.run_id is not None and (run := await _run(db, req.run_id)) is not None:
        out["run"] = run
    mrun = await _machine_run(db, req.machine_run_id) if req.machine_run_id else None
    if mrun is not None:
        out["machine_run"] = mrun
    return out
