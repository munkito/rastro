"""Pasos `filter` y `select` (F5-PLAN §1.4): eligen entidades con tipo (con herencia), expresión
y, en `select`, bookmark. `filter` mira dentro de W; `select`, en todo el alcance S."""

import uuid

from rastro_api.core.graph.typeinfo import CatalogLike
from rastro_api.core.machines import scope
from rastro_api.core.machines.deps import Ctx
from rastro_api.core.machines.expr_budget import STEP_BUDGET, Meter
from rastro_api.core.machines.state import StepDone, StepFailed
from rastro_sdk.machines import EntityView, ExprCostExceeded, ExprError, parse
from rastro_sdk.machines.model import FilterStep, SelectStep


def is_type(catalog: CatalogLike, wanted: str, type_id: str) -> bool:
    return wanted == type_id or catalog.is_ancestor(wanted, type_id)


async def matching(
    catalog: CatalogLike,
    items: list[tuple[uuid.UUID, EntityView]],
    step: FilterStep | SelectStep,
    *,
    budget: int = STEP_BUDGET,
) -> list[uuid.UUID]:
    """Lanza `ExprCostExceeded` si una evaluación pasa del tope de coste o si el paso entero
    pasa de `budget` nodos. Cede el bucle de eventos cada pocas entidades."""
    meter = Meter(budget)
    expr = parse(step.where) if step.where else None
    bookmark = step.bookmark if isinstance(step, SelectStep) else None
    out = []
    for eid, view in items:
        if step.type and not is_type(catalog, step.type, view.type_id):
            continue
        if bookmark and view.bookmark != bookmark:
            continue
        if expr is not None:
            await meter.tick()
            if not meter.evaluate(expr, view):
                continue
        out.append(eid)
    return out


async def run_choose(
    ctx: Ctx, step: FilterStep | SelectStep, index: int, seq: int
) -> StepDone | StepFailed:
    run, now = ctx.run, scope.now()
    kind = "filter" if isinstance(step, FilterStep) else "select"
    items = await scope.views(ctx.db, run, working=isinstance(step, FilterStep))
    try:
        chosen = await matching(ctx.deps.catalog, items, step)
    except ExprCostExceeded:
        return StepFailed(now, "expr_cost")
    except ExprError as exc:  # validada al guardar: solo si cambió el evaluador
        return StepFailed(now, "internal", f"expresión no válida: {exc.code}")
    await scope.set_working(ctx.db, run, chosen)
    row = scope.add_step(
        ctx.db, run, seq=seq, index=index, kind=kind, status="done",
        inputs=len(items), outputs=len(chosen),
    )  # fmt: skip
    ctx.deps.out.emit(scope.step_event("step_started", row))
    ctx.deps.out.emit(scope.finished_event(row, chosen))
    return StepDone(now, await scope.count(ctx.db, run.id))
