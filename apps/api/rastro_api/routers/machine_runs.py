"""Ejecuciones de machines: lanzar, consultar, pausar, reanudar, cancelar y responder
(F5-07, F5-10, F5-11; docs/api/F5.md §2). La lógica está en `core/machines`."""

from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.audit.log import record
from rastro_api.core.auth.deps import DB, CurrentUser
from rastro_api.core.cases.access import ensure_can_write, load_case, load_graph, parse_id
from rastro_api.core.machines import scope, views
from rastro_api.core.machines.advance import flush
from rastro_api.core.machines.control import control
from rastro_api.core.machines.deps import Deps
from rastro_api.core.machines.events import enqueue_advance
from rastro_api.core.machines.launch import LaunchRejected, launch
from rastro_api.core.machines.state import Answer, Cancel, Event, Pause, Rejected, Resume
from rastro_api.core.transforms.registry import TransformRegistry
from rastro_api.core.transforms.remote import with_remotes
from rastro_api.core.transforms.runs import legal_basis_ok
from rastro_api.db.machine_models import MACHINE_RUN_STATUSES, MachineRun, MachineRunEntity
from rastro_api.db.models import User
from rastro_api.routers.common import master_key

router = APIRouter(tags=["machines"])


class LaunchIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    machine_ref: str = Field(min_length=1, max_length=100)
    # el recuento lo valida launch (422 invalid_entity_count); aquí solo un tope contra abusos
    entity_ids: list[str] = Field(max_length=10_000)
    confirm: bool = False
    disclaimers_accepted: bool = False
    # la huella que el cliente revisó (`definition_sha256` del detalle); si cambió, 409
    definition_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")


class AnswerIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    prompt_id: str = Field(min_length=1, max_length=64)
    answer: Literal["continue", "stop"]


def _transforms(request: Request) -> TransformRegistry:
    reg: TransformRegistry = request.app.state.transforms
    return reg


@router.post("/api/graphs/{graph_id}/machine-runs", status_code=202)
async def start(graph_id: str, body: LaunchIn, request: Request, user: CurrentUser, db: DB) -> Any:
    graph, role = await load_graph(db, user, graph_id)
    ensure_can_write(user, role)
    case, _ = await load_case(db, user, str(graph.case_id))
    try:
        run = await launch(
            db,
            machines=request.app.state.machines,
            transforms=_transforms(request),
            catalog=request.app.state.catalog,
            user=user,
            graph=graph,
            case=case,
            machine_ref=body.machine_ref,
            entity_ids=body.entity_ids,
            confirm=body.confirm,
            disclaimers_accepted=body.disclaimers_accepted,
            definition_sha256=body.definition_sha256,
        )
    except LaunchRejected as exc:
        return JSONResponse(exc.body(), status_code=exc.status)
    await db.commit()
    await enqueue_advance(request.app.state.arq, run.id, 0)
    return await views.full(db, run)


async def _load(db: AsyncSession, user: User, run_id: str) -> MachineRun:
    run = await db.get(MachineRun, parse_id(run_id))
    if run is None:
        raise HTTPException(404, "not_found")
    await load_graph(db, user, str(run.graph_id))  # 404 si no puede ver el caso
    return run


@router.get("/api/machine-runs/{run_id}")
async def get_run(run_id: str, user: CurrentUser, db: DB) -> dict[str, Any]:
    return await views.full(db, await _load(db, user, run_id))


@router.get("/api/graphs/{graph_id}/machine-runs")
async def list_runs(
    graph_id: str,
    user: CurrentUser,
    db: DB,
    status: Annotated[str | None, Query(max_length=16)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
) -> list[dict[str, Any]]:
    graph, _ = await load_graph(db, user, graph_id)
    if status is not None and status not in MACHINE_RUN_STATUSES:
        raise HTTPException(422, "invalid_status")
    stmt = select(MachineRun).where(MachineRun.graph_id == graph.id)
    if status is not None:
        stmt = stmt.where(MachineRun.status == status)
    stmt = stmt.order_by(MachineRun.created_at.desc(), MachineRun.id).offset(offset).limit(limit)
    runs = list((await db.scalars(stmt)).all())
    names = await views.usernames(db, {r.created_by for r in runs})
    out = []
    for r in runs:
        entities = await scope.count(db, r.id)
        out.append(views.run_out(r, username=names.get(r.created_by), entities=entities))
    return out


@router.get("/api/machine-runs/{run_id}/entities")
async def run_entities(
    run_id: str,
    user: CurrentUser,
    db: DB,
    limit: Annotated[int, Query(ge=1, le=20_000)] = 20_000,
    offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
) -> list[dict[str, Any]]:
    run = await _load(db, user, run_id)
    rows = await db.scalars(
        select(MachineRunEntity)
        .where(MachineRunEntity.run_id == run.id)
        .order_by(MachineRunEntity.step_seq, MachineRunEntity.entity_id)
        .offset(offset)
        .limit(limit)
    )
    return [
        {
            "entity_id": str(e.entity_id),
            "step_seq": e.step_seq,
            "created": e.created,
            "working": e.ws_gen == run.ws_gen,
        }
        for e in rows.all()
    ]


async def _control(
    request: Request, db: AsyncSession, user: User, run_id: str, event: Event, action: str,
    **details: Any,
) -> Any:  # fmt: skip
    run = await _load(db, user, run_id)
    _, role = await load_graph(db, user, str(run.graph_id))
    ensure_can_write(user, role)
    if isinstance(event, Resume):
        case, _ = await load_case(db, user, str(run.case_id))
        if not legal_basis_ok(case):
            raise HTTPException(403, "legal_basis_required")
    deps = Deps(
        redis=request.app.state.redis,
        registry=await with_remotes(db, _transforms(request)),
        catalog=request.app.state.catalog,
        master=master_key(),
    )
    try:
        run = await control(db, run.id, deps, event)
    except Rejected as exc:
        await db.rollback()
        return JSONResponse({"detail": exc.code, "info": ""}, status_code=409)
    record(
        db, actor=user.username, action=action, case_id=run.case_id, target=run.machine_ref,
        details={"machine_run_id": str(run.id), **details},
    )  # fmt: skip
    await db.commit()
    await flush(deps.out, run.id, request.app.state.arq)
    return JSONResponse(await views.full(db, run), status_code=202)


def _now() -> datetime:
    return datetime.now(UTC)


@router.post("/api/machine-runs/{run_id}/pause", status_code=202)
async def pause(run_id: str, request: Request, user: CurrentUser, db: DB) -> Any:
    return await _control(request, db, user, run_id, Pause(_now()), "machine.paused")


@router.post("/api/machine-runs/{run_id}/resume", status_code=202)
async def resume(run_id: str, request: Request, user: CurrentUser, db: DB) -> Any:
    return await _control(request, db, user, run_id, Resume(_now()), "machine.resumed")


@router.post("/api/machine-runs/{run_id}/cancel", status_code=202)
async def cancel(run_id: str, request: Request, user: CurrentUser, db: DB) -> Any:
    return await _control(request, db, user, run_id, Cancel(_now()), "machine.cancelled")


@router.post("/api/machine-runs/{run_id}/answer", status_code=202)
async def answer(run_id: str, body: AnswerIn, request: Request, user: CurrentUser, db: DB) -> Any:
    event = Answer(_now(), body.prompt_id, body.answer)
    return await _control(
        request, db, user, run_id, event, "machine.prompt_answered",
        prompt_id=body.prompt_id, answer=body.answer,
    )  # fmt: skip
