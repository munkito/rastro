"""Puntos de entrada del motor: avanzar (worker), barrer (worker) y controlar (API).

Cada uno bloquea la fila de la ejecución, aplica el evento y deja la sesión lista para el
`commit`; quien llama confirma y después vacía la bandeja con `advance.flush`.
"""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.machines import steps_run
from rastro_api.core.machines.advance import check_author, drive, load, now
from rastro_api.core.machines.deps import Deps
from rastro_api.core.machines.state import ADVANCING, Advance, Event, StepFailed, Tick
from rastro_api.db.machine_models import MachineRun


async def advance_run(db: AsyncSession, run_id: uuid.UUID, seq: int, deps: Deps) -> str | None:
    """Un avance idempotente: si el `step_seq` ya no es `seq` o el estado no avanza, nada."""
    ctx = await load(db, run_id, deps)
    if ctx is None:
        return None
    run = ctx.run
    if run.step_seq != seq or run.status not in ADVANCING:
        return run.status
    perm = await check_author(ctx)
    pending = await steps_run.children_pending(ctx)
    state = await drive(ctx, Advance(now(), perm, pending), perm=perm)
    return state.status


async def tick_run(db: AsyncSession, run_id: uuid.UUID, deps: Deps) -> MachineRun | None:
    """Plazos vencidos y avances perdidos. Una ejecución que otro tiene bloqueada se salta."""
    ctx = await load(db, run_id, deps, skip_locked=True)
    if ctx is None:
        return None
    await drive(ctx, Tick(now()))
    return ctx.run


async def control(db: AsyncSession, run_id: uuid.UUID, deps: Deps, event: Event) -> MachineRun:
    """Pausa, reanudar, cancelar o responder. Lanza `Rejected` (409) si el estado no lo admite."""
    ctx = await load(db, run_id, deps)
    if ctx is None:
        raise LookupError(run_id)
    await drive(ctx, event)
    return ctx.run


async def fail_run(db: AsyncSession, run_id: uuid.UUID, deps: Deps, code: str = "internal") -> None:
    """Cierra en error una ejecución cuyo avance falló de forma inesperada."""
    ctx = await load(db, run_id, deps)
    if ctx is not None:
        await drive(ctx, StepFailed(now(), code))
