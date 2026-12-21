"""Pasos `run` y `parallel` (F5-08): ejecuciones de transform normales sobre W con `create_run`
(caché, cuotas, reparto justo, disclaimers, procedencia y auditoría `transform.run` con
`machine_run_id`). Más de `MAX_INPUTS` entradas se parten en varias ejecuciones.

El paso queda «en curso» hasta que terminan todas sus hijas; entonces `finish` hace W = lo que
devolvieron (la unión de las ramas en `parallel`)."""

import uuid
from collections.abc import Sequence

from sqlalchemy import func, select

from rastro_api.core.machines import caps, scope
from rastro_api.core.machines.deps import Ctx
from rastro_api.core.machines.state import CapacityFull, StepDone, StepFailed
from rastro_api.core.transforms.runs import MAX_INPUTS, RunOrigin, RunRejected, create_run
from rastro_api.db.graph_models import Provenance
from rastro_api.db.models import Graph
from rastro_api.db.transform_models import TransformJob, TransformRun
from rastro_sdk.machines.model import ParallelStep, RunStep

DEFAULT_LIMIT = 12  # el de `POST /api/graphs/{id}/runs`
NO_INPUTS = "sin entradas aplicables"
# lo que `create_run` rechaza, como error de la ejecución
REJECTED = {
    "transform_not_found": "transform_unavailable",
    "disclaimer_required": "transform_unavailable",
    "quota_exceeded": "quota_exceeded",
    "api_key_missing": "api_key_missing",
    "legal_basis_required": "legal_basis_required",
    "too_many_pending_jobs": "max_jobs",
}


async def children_pending(ctx: Ctx) -> bool:
    run = ctx.run
    n = await ctx.db.scalar(
        select(func.count())
        .select_from(TransformRun)
        .where(
            TransformRun.machine_run_id == run.id,
            TransformRun.machine_step == run.step_seq,
            TransformRun.status.in_(("queued", "running")),
        )
    )
    return bool(n)


def _branches(step: RunStep | ParallelStep) -> Sequence[RunStep]:
    return (step,) if isinstance(step, RunStep) else step.branches


async def start(
    ctx: Ctx, step: RunStep | ParallelStep, index: int, seq: int
) -> StepDone | StepFailed | CapacityFull | None:
    run, db, deps, now = ctx.run, ctx.db, ctx.deps, scope.now()
    reg = deps.registry
    items = await scope.views(db, run)
    plans = []
    for branch in _branches(step):
        spec = reg.get(branch.transform)
        if spec is None:
            return StepFailed(now, "transform_unavailable")
        plans.append((branch, [eid for eid, v in items if reg.applies(spec, v.type_id)]))
    total = sum(len(ids) for _, ids in plans)
    if total:
        assert ctx.user is not None
        fit = await caps.fits(db, ctx.user.id, run.jobs, total)
        if fit is caps.Fit.MAX_JOBS:
            return StepFailed(now, "max_jobs")
        if fit is caps.Fit.FULL:
            return CapacityFull(now)
    kind = "run" if isinstance(step, RunStep) else "parallel"
    for j, (branch, ids) in enumerate(plans):
        try:
            run_ids = await _launch(ctx, branch, ids, seq)
        except RunRejected as exc:
            return StepFailed(now, REJECTED.get(exc.code, "transform_unavailable"))
        row = scope.add_step(
            db, run, seq=seq, index=index, kind=kind,
            path=str(index) if kind == "run" else f"{index}.{j}",
            status="running" if ids else "done", transform_run_ids=run_ids, inputs=len(ids),
            note=None if ids else NO_INPUTS,
        )  # fmt: skip
        deps.out.emit(scope.step_event("step_started", row))
        if not ids:
            deps.out.emit(scope.finished_event(row, []))
    run.jobs += total
    if total:
        return None
    await scope.set_working(db, run, [])
    return StepDone(now, await scope.count(db, run.id))


async def _launch(ctx: Ctx, branch: RunStep, ids: list[uuid.UUID], seq: int) -> list[uuid.UUID]:
    run, db, deps = ctx.run, ctx.db, ctx.deps
    graph = await db.get(Graph, run.graph_id)
    assert graph is not None and ctx.user is not None and ctx.case is not None
    out = []
    for start_at in range(0, len(ids), MAX_INPUTS):
        tr, jobs = await create_run(
            db,
            deps.redis,
            registry=deps.registry,
            master=deps.master,
            user=ctx.user,
            graph=graph,
            case=ctx.case,
            transform_id=branch.transform,
            entity_ids=[str(i) for i in ids[start_at : start_at + MAX_INPUTS]],
            limit=branch.limit or DEFAULT_LIMIT,
            settings=dict(branch.settings),
            disclaimer_accepted=False,  # aceptados al lanzar (428 si no)
            origin=RunOrigin(machine_run_id=run.id, machine_step=seq),
        )
        out.append(tr.id)
        deps.out.jobs += [j.id for j in jobs]
    return out


async def _row_produced(
    ctx: Ctx, run_ids: list[uuid.UUID], scope_ids: set[uuid.UUID]
) -> list[uuid.UUID]:
    if not run_ids:
        return []
    rows = await ctx.db.scalars(
        select(Provenance.subject_id)
        .where(
            Provenance.graph_id == ctx.run.graph_id,
            Provenance.subject_kind == "entity",
            Provenance.run_id.in_(run_ids),
        )
        .distinct()
    )
    return sorted((i for i in rows.all() if i in scope_ids), key=str)


async def finish(ctx: Ctx, seq: int) -> StepDone:
    """Cierra el paso: W = lo que devolvieron sus hijas; cada fila con sus salidas y errores."""
    run, db, now = ctx.run, ctx.db, scope.now()
    ids = await scope.produced(db, run, seq)
    await scope.set_working(db, run, ids)
    found = set(ids)
    for row in await scope.step_rows(db, run.id, seq):
        if row.status != "running":
            continue
        stats = (
            await db.execute(
                select(
                    func.coalesce(func.sum(TransformJob.results), 0),
                    func.count().filter(TransformJob.status == "error"),
                    func.count().filter(TransformJob.cached.is_(True)),
                ).where(TransformJob.run_id.in_(row.transform_run_ids))
            )
        ).one()
        row.status, row.finished_at, row.outputs = "done", now, int(stats[0])
        if stats[1]:
            row.note = f"{int(stats[1])} jobs con error"
        produced = await _row_produced(ctx, list(row.transform_run_ids), found)
        event = scope.finished_event(row, produced, cached=int(stats[2]), failed=int(stats[1]))
        ctx.deps.out.emit(event)
    return StepDone(now, await scope.count(db, run.id))


async def finish_waiting(ctx: Ctx, seq: int, status: str = "done") -> StepDone:
    """Cierra un `wait` o un `prompt_user` respondido; W no cambia."""
    run, db, now = ctx.run, ctx.db, scope.now()
    for row in await scope.step_rows(db, run.id, seq):
        if row.status == "running":
            row.status, row.finished_at = status, now
            ctx.deps.out.emit(scope.finished_event(row, []))
    return StepDone(now, await scope.count(db, run.id))
