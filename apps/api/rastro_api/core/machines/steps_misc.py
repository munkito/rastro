"""Pasos `bookmark` y `delete_unselected` (con operaciones del grafo, autor `machine:<ref>`) y el
registro de `prompt_user` y `wait`, que acaban en otro avance (F5-PLAN §1.4)."""

import uuid
from typing import Any

from sqlalchemy import select

from rastro_api.core.graph.model import MAX_DELETE_IDS
from rastro_api.core.graph.ops import InvalidOps, OpIn, OpsOutcome, QuotaExceeded, submit_ops
from rastro_api.core.machines import scope
from rastro_api.core.machines.deps import Ctx
from rastro_api.core.machines.state import StepDone, StepFailed
from rastro_api.db.models import Graph
from rastro_sdk.machines.model import BookmarkStep

OP_NS = uuid.UUID("6a3c3c1e-2f0b-4c84-9a52-5d7b1f3e9c21")
OPS_PER_SUBMIT = 1000


async def submit(ctx: Ctx, ops: list[OpIn]) -> OpsOutcome:
    """Aplica operaciones como la machine (`author_kind = machine`); quien llama confirma."""
    run = ctx.run
    version = await ctx.db.scalar(
        select(Graph.version).where(Graph.id == run.graph_id).with_for_update()
    )
    return await submit_ops(
        ctx.db,
        run.graph_id,
        int(version or 0),
        ops,
        catalog=ctx.deps.catalog,
        author=ctx.author,
        author_kind="machine",
    )


def op_id(run_id: uuid.UUID, seq: int, key: str) -> uuid.UUID:
    """Determinista: si el avance se repite tras un fallo, la operación no se aplica dos veces."""
    return uuid.uuid5(OP_NS, f"{run_id}:{seq}:{key}")


def _hint(ctx: Ctx, version: int) -> None:
    ctx.deps.out.emit({"type": "ops_hint", "graph_id": str(ctx.run.graph_id), "version": version})


async def run_bookmark(ctx: Ctx, step: BookmarkStep, index: int, seq: int) -> StepDone | StepFailed:
    run, now = ctx.run, scope.now()
    items = await scope.views(ctx.db, run)
    todo = [eid for eid, view in items if view.bookmark != step.color]
    try:
        for start in range(0, len(todo), OPS_PER_SUBMIT):
            ops = [
                OpIn(
                    op_id(run.id, seq, str(eid)),
                    "update_entity",
                    {"id": str(eid), "set": {"bookmark": step.color}},
                )
                for eid in todo[start : start + OPS_PER_SUBMIT]
            ]
            out = await submit(ctx, ops)
            _hint(ctx, out.version)
    except (InvalidOps, QuotaExceeded) as exc:
        return StepFailed(now, "internal", f"no se pudo marcar: {type(exc).__name__}")
    row = scope.add_step(
        ctx.db, run, seq=seq, index=index, kind="bookmark", status="done",
        inputs=len(items), outputs=len(items),
    )  # fmt: skip
    ctx.deps.out.emit(scope.step_event("step_started", row))
    ctx.deps.out.emit(scope.finished_event(row, [eid for eid, _ in items]))
    return StepDone(now, await scope.count(ctx.db, run.id))


async def run_delete(ctx: Ctx, index: int, seq: int) -> StepDone | StepFailed:
    """Borra C \\ W en una sola operación `delete` (varias solo si pasa de 50.000 ids, todas en
    un intervalo seguido) y guarda el intervalo para deshacerlo (F5-09)."""
    run, now = ctx.run, scope.now()
    victims = await scope.created_outside(ctx.db, run)
    values: dict[str, Any] = {"inputs": len(victims), "outputs": 0}
    if victims:
        ops = [
            OpIn(
                op_id(run.id, seq, f"delete{n}"),
                "delete",
                {"entity_ids": [str(e) for e in victims[start : start + MAX_DELETE_IDS]]},
            )
            for n, start in enumerate(range(0, len(victims), MAX_DELETE_IDS))
        ]
        try:
            out = await submit(ctx, ops)
        except (InvalidOps, QuotaExceeded) as exc:
            return StepFailed(now, "internal", f"no se pudo borrar: {type(exc).__name__}")
        seqs = [int(r["seq"]) for r in out.results]
        values.update(op_seq_from=min(seqs), op_seq_to=max(seqs), outputs=len(victims))
        _hint(ctx, out.version)
    else:
        values["note"] = "nada que borrar"
    row = scope.add_step(
        ctx.db, run, seq=seq, index=index, kind="delete_unselected", status="done", **values
    )
    ctx.deps.out.emit(scope.step_event("step_started", row))
    ctx.deps.out.emit(scope.finished_event(row, []))
    return StepDone(now, await scope.count(ctx.db, run.id))


def start_waiting(ctx: Ctx, kind: str, index: int, seq: int) -> None:
    """`prompt_user` y `wait`: la fila queda «en curso» hasta el avance que los cierra."""
    row = scope.add_step(ctx.db, ctx.run, seq=seq, index=index, kind=kind)
    ctx.deps.out.emit(scope.step_event("step_started", row))
