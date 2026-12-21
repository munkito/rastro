"""Pasos `filter` y `select` (F5-PLAN §1.4): eligen entidades con tipo (con herencia), expresión
y, en `select`, bookmark. `filter` mira dentro de W; `select`, en todo el alcance S."""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.graph.typeinfo import CatalogLike
from rastro_api.core.machines import scope, view_batches
from rastro_api.core.machines.deps import Ctx
from rastro_api.core.machines.expr_budget import STEP_BUDGET, Meter
from rastro_api.core.machines.state import ERROR_MESSAGES, StepDone, StepFailed
from rastro_sdk.machines import EntityView, ExprCostExceeded, ExprError, parse
from rastro_sdk.machines.model import FilterStep, SelectStep


def is_type(catalog: CatalogLike, wanted: str, type_id: str) -> bool:
    return wanted == type_id or catalog.is_ancestor(wanted, type_id)


def _passes(catalog: CatalogLike, step: FilterStep | SelectStep, view: EntityView) -> bool:
    """Tipo (con herencia) y, en `select`, bookmark: lo que no necesita propiedades."""
    if step.type and not is_type(catalog, step.type, view.type_id):
        return False
    bookmark = step.bookmark if isinstance(step, SelectStep) else None
    return not (bookmark and view.bookmark != bookmark)


async def matching(
    catalog: CatalogLike,
    items: list[tuple[uuid.UUID, EntityView]],
    step: FilterStep | SelectStep,
    *,
    budget: int = STEP_BUDGET,
    meter: Meter | None = None,
) -> list[uuid.UUID]:
    """Lanza `ExprCostExceeded` si una evaluación pasa del tope de coste o si el paso entero
    pasa de `budget` nodos (o del `meter` compartido entre tandas). Cede el bucle de eventos
    cada pocas entidades."""
    meter = meter or Meter(budget)
    expr = parse(step.where) if step.where else None
    out = []
    for eid, view in items:
        if not _passes(catalog, step, view):
            continue
        if expr is not None:
            await meter.tick()
            if not meter.evaluate(expr, view):
                continue
        out.append(eid)
    return out


async def choose(
    db: AsyncSession,
    graph_id: uuid.UUID,
    catalog: CatalogLike,
    items: list[tuple[uuid.UUID, EntityView, int]],
    step: FilterStep | SelectStep,
    *,
    budget: int = STEP_BUDGET,
) -> list[uuid.UUID]:
    """`items` sin propiedades (con sus bytes). Sin `where` no se leen; con `where`, solo las de
    las que pasan tipo y bookmark, por tandas (`view_batches`), y nunca más de `STEP_MAX_BYTES`
    en total: si no caben, `PropsTooLarge` antes de leer nada (auditoría 21/12, F2)."""
    keep = [(eid, size) for eid, view, size in items if _passes(catalog, step, view)]
    if not step.where:
        return [eid for eid, _ in keep]
    total, limit = sum(size for _, size in keep), view_batches.STEP_MAX_BYTES
    if total > limit:
        raise view_batches.PropsTooLarge(total, limit)
    meter, out = Meter(budget), []
    for batch in view_batches.plan(keep):
        loaded = await view_batches.load(db, graph_id, batch)
        got = [(eid, loaded[eid]) for eid in batch if eid in loaded]
        del loaded
        out += await matching(catalog, got, step, meter=meter)
    return out


async def run_choose(
    ctx: Ctx, step: FilterStep | SelectStep, index: int, seq: int
) -> StepDone | StepFailed:
    run, now = ctx.run, scope.now()
    kind = "filter" if isinstance(step, FilterStep) else "select"
    items = await scope.heads(ctx.db, run, working=isinstance(step, FilterStep))
    try:
        chosen = await choose(ctx.db, run.graph_id, ctx.deps.catalog, items, step)
    except view_batches.PropsTooLarge as exc:
        mib = exc.limit // (1024 * 1024)
        return StepFailed(
            now, "props_too_large", f"{ERROR_MESSAGES['props_too_large']} ({mib} MiB)"
        )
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
