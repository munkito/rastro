"""La ejecución de machine tal como la devuelven la API y el WebSocket (docs/api/F5.md §2.2)."""

import uuid
from collections.abc import Sequence
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.machines import scope
from rastro_api.core.machines.advance import public_prompt
from rastro_api.db.machine_models import MachineRun, MachineRunStep
from rastro_api.db.models import User
from rastro_api.db.transform_models import TransformJob, TransformRun


def _iso(value: Any) -> str | None:
    return value.isoformat() if value is not None else None


def step_out(
    row: MachineRunStep, stats: dict[uuid.UUID, tuple[int, int]] | None = None
) -> dict[str, Any]:
    """`cached` y `failed`: jobs de sus ejecuciones hijas que salieron de la caché o fallaron."""
    pairs = [(stats or {}).get(i, (0, 0)) for i in row.transform_run_ids]
    return {
        "seq": row.seq,
        "path": row.path,
        "index": row.index,
        "kind": row.kind,
        "status": row.status,
        "transform_run_ids": [str(i) for i in row.transform_run_ids],
        "inputs": row.inputs,
        "outputs": row.outputs,
        "note": row.note,
        "cached": sum(c for c, _ in pairs),
        "failed": sum(f for _, f in pairs),
        "op_seq_from": row.op_seq_from,
        "op_seq_to": row.op_seq_to,
        "started_at": _iso(row.started_at),
        "finished_at": _iso(row.finished_at),
    }


def run_out(
    run: MachineRun,
    *,
    username: str | None,
    entities: int,
    steps: Sequence[MachineRunStep] | None = None,
    stats: dict[uuid.UUID, tuple[int, int]] | None = None,
) -> dict[str, Any]:
    definition = run.definition or {}
    out: dict[str, Any] = {
        "id": str(run.id),
        "graph_id": str(run.graph_id),
        "case_id": str(run.case_id),
        "machine_ref": run.machine_ref,
        "display_name": definition.get("display_name", run.machine_ref),
        "origin": run.origin,
        "schedule_id": str(run.schedule_id) if run.schedule_id else None,
        "status": run.status,
        "step_index": run.step_index,
        "step_seq": run.step_seq,
        "steps_total": len(definition.get("steps", [])),
        "pause_requested": run.pause_requested,
        "confirmed": run.confirmed,
        "prompt": public_prompt(run.prompt, definition, run.step_index)
        if run.status == "waiting_user"
        else None,
        "resume_at": _iso(run.resume_at),
        "deadline_at": _iso(run.deadline_at),
        "jobs": run.jobs,
        "entities": entities,
        "error": run.error,
        "diff": run.diff,
        "definition_sha256": run.definition_sha256,
        "created_by": {"id": str(run.created_by), "username": username},
        "created_at": _iso(run.created_at),
        "finished_at": _iso(run.finished_at),
    }
    if steps is not None:
        out["steps"] = [step_out(s, stats) for s in steps]
    return out


async def full(db: AsyncSession, run: MachineRun, *, with_steps: bool = True) -> dict[str, Any]:
    username = await db.scalar(select(User.username).where(User.id == run.created_by))
    steps = None
    if with_steps:
        rows = await db.scalars(
            select(MachineRunStep)
            .where(MachineRunStep.run_id == run.id)
            .order_by(MachineRunStep.seq, MachineRunStep.path)
        )
        steps = list(rows.all())
    stats = await job_stats(db, run.id) if with_steps else None
    entities = await scope.count(db, run.id)
    return run_out(run, username=username, entities=entities, steps=steps, stats=stats)


async def job_stats(db: AsyncSession, run_id: uuid.UUID) -> dict[uuid.UUID, tuple[int, int]]:
    """Por ejecución hija: jobs de la caché y jobs con error."""
    rows = await db.execute(
        select(
            TransformJob.run_id,
            func.count().filter(TransformJob.cached.is_(True)),
            func.count().filter(TransformJob.status == "error"),
        )
        .join(TransformRun, TransformRun.id == TransformJob.run_id)
        .where(TransformRun.machine_run_id == run_id)
        .group_by(TransformJob.run_id)
    )
    return {r: (int(c), int(f)) for r, c, f in rows.all()}


async def usernames(db: AsyncSession, ids: set[uuid.UUID]) -> dict[uuid.UUID, str]:
    if not ids:
        return {}
    rows = await db.execute(select(User.id, User.username).where(User.id.in_(ids)))
    return {i: n for i, n in rows.all()}
