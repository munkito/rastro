"""Transforms aplicables y ejecuciones (F2-03, F2-04, F2-05, F2-15)."""

from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from rastro_api.core.auth.deps import DB, CurrentUser, RedisDep
from rastro_api.core.cases.access import ensure_can_write, load_case, load_graph, parse_id
from rastro_api.core.transforms import queue, quota
from rastro_api.core.transforms.registry import TransformRegistry
from rastro_api.core.transforms.remote import remote_fields, with_remotes
from rastro_api.core.transforms.runs import (
    RunRejected,
    accepted_disclaimers,
    cancel_run,
    create_run,
    disclaimer_hash,
)
from rastro_api.db.transform_models import TransformJob, TransformRun, TransformSettings
from rastro_api.routers.common import master_key
from rastro_sdk import TransformSpec

router = APIRouter(tags=["transforms"])


class RunIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    transform_id: str = Field(min_length=1, max_length=200)
    # el recuento lo valida create_run (422 invalid_entity_count); aquí solo un tope contra abusos
    entity_ids: list[str] = Field(max_length=10_000)
    limit: int = 12
    settings: dict[str, Any] = Field(default_factory=dict, max_length=50)
    disclaimer_accepted: bool = False


def registry(request: Request) -> TransformRegistry:
    reg: TransformRegistry = request.app.state.transforms
    return reg


def spec_out(spec: TransformSpec, types: list[str], accepted: bool = False) -> dict[str, Any]:
    return {
        "id": spec.id,
        "version": spec.version,
        "display_name": spec.display_name,
        "description": spec.description,
        "set": spec.transform_set,
        "source": spec.source,
        "inputs": list(spec.inputs),
        "outputs": list(spec.outputs),
        "settings": {k: dict(v) for k, v in spec.settings.items()},
        "personal_data": spec.personal_data,
        "active": spec.active,
        "disclaimer": spec.disclaimer,
        "disclaimer_accepted": accepted,
        "requires_api_key": spec.requires_api_key,
        "optional_api_key": spec.optional_api_key,
        "applies_to": types,
        **remote_fields(spec),
    }


@router.get("/api/transforms")
async def list_transforms(
    request: Request,
    user: CurrentUser,
    db: DB,
    redis: RedisDep,
    type: Annotated[list[str], Query(max_length=100)] = [],  # noqa: B006
) -> list[dict[str, Any]]:
    """Los transforms activos; con `type`, solo los que aplican a alguno, y a cuáles."""
    reg = await with_remotes(db, registry(request))
    enabled = await reg.enabled_ids(db)
    accepted = await accepted_disclaimers(db, user)
    out = []
    for spec in reg.all():
        if spec.id not in enabled:
            continue
        applies = [t for t in type if reg.applies(spec, t)]
        if type and not applies:
            continue
        ok = bool(spec.disclaimer) and (spec.id, disclaimer_hash(spec.disclaimer or "")) in accepted
        item = spec_out(spec, applies, ok)
        admin = await db.get(TransformSettings, spec.id)
        item["quota"] = {
            "daily": admin.user_daily_quota if admin else None,
            "monthly": admin.user_monthly_quota if admin else None,
            # F2-07: el contador del usuario es visible en la interfaz
            "used": await quota.usage(redis, f"user:{user.id}:{spec.id}"),
        }
        out.append(item)
    return out


def run_out(run: TransformRun, jobs: list[TransformJob]) -> dict[str, Any]:
    return {
        "id": str(run.id),
        "graph_id": str(run.graph_id),
        "transform_id": run.transform_id,
        "transform_version": run.transform_version,
        "status": run.status,
        "limit": run.limit,
        "total": run.total,
        "finished": run.finished,
        "failed": run.failed,
        "created_at": run.created_at.isoformat() if run.created_at else None,
        "jobs": [
            {
                "id": str(j.id),
                "input_entity_id": str(j.input_entity_id),
                "status": j.status,
                "cached": j.cached,
                "results": j.results,
                "error": j.error,
            }
            for j in jobs
        ],
    }


@router.post("/api/graphs/{graph_id}/runs", status_code=202)
async def start_run(
    graph_id: str, body: RunIn, request: Request, user: CurrentUser, db: DB, redis: RedisDep
) -> Any:
    graph, role = await load_graph(db, user, graph_id)
    ensure_can_write(user, role)
    case, _ = await load_case(db, user, str(graph.case_id))
    try:
        run, jobs = await create_run(
            db,
            redis,
            registry=await with_remotes(db, registry(request)),
            master=master_key(),
            user=user,
            graph=graph,
            case=case,
            transform_id=body.transform_id,
            entity_ids=body.entity_ids,
            limit=body.limit,
            settings=body.settings,
            disclaimer_accepted=body.disclaimer_accepted,
        )
    except RunRejected as exc:
        return JSONResponse({"detail": exc.code, "info": exc.detail}, status_code=exc.status)
    await db.commit()
    await queue.enqueue(request.app.state.arq, [j.id for j in jobs])
    return run_out(run, jobs)


async def _load_run(db: DB, user: CurrentUser, run_id: str) -> TransformRun:
    run = await db.get(TransformRun, parse_id(run_id))
    if run is None:
        raise HTTPException(404, "not_found")
    await load_graph(db, user, str(run.graph_id))  # 404 si no puede ver el caso
    return run


@router.get("/api/runs/{run_id}")
async def get_run(run_id: str, user: CurrentUser, db: DB) -> dict[str, Any]:
    run = await _load_run(db, user, run_id)
    jobs = (await db.scalars(select(TransformJob).where(TransformJob.run_id == run.id))).all()
    return run_out(run, list(jobs))


@router.post("/api/runs/{run_id}/cancel", status_code=202)
async def cancel(
    run_id: str, request: Request, user: CurrentUser, db: DB, redis: RedisDep
) -> dict[str, str]:
    run = await _load_run(db, user, run_id)
    _, role = await load_graph(db, user, str(run.graph_id))
    ensure_can_write(user, role)
    cancelled = await cancel_run(db, redis, run)
    await db.commit()
    await queue.remove(request.app.state.arq, cancelled)
    await redis.publish(queue.channel(run.id), '{"type":"cancelled"}')
    return {"status": run.status}
