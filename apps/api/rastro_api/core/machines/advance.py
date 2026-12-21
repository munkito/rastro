"""Adaptador del motor a la BD (F5 · E4): carga la ejecución bloqueada, le pasa eventos a
`engine.step`, ejecuta sus acciones y guarda el estado. Lo usan el job `advance_machine`, el
barrido y los controles de la API. Quien llama confirma y después vacía la bandeja (`flush`).
"""

import uuid
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.audit.log import record
from rastro_api.core.machines import engine, steps_misc, steps_run, steps_select
from rastro_api.core.machines.deps import Ctx, Deps
from rastro_api.core.machines.events import FINAL_EVENTS, Outbox, enqueue_advance, publish
from rastro_api.core.machines.perms import author_problem
from rastro_api.core.machines.state import (
    TERMINAL,
    Action,
    Ask,
    CancelChildren,
    Emit,
    Enqueue,
    Event,
    Failed,
    FinishStep,
    RunState,
    StartStep,
    StepDone,
    StepPlan,
)
from rastro_api.core.machines.validation import confirm_reasons, key_sources, thaw
from rastro_api.core.transforms import queue
from rastro_api.core.transforms.runs import cancel_run
from rastro_api.db.machine_models import MachineRun, MachineRunStep
from rastro_api.db.models import Case, User
from rastro_api.db.notification_models import Notification
from rastro_api.db.transform_models import TransformRun
from rastro_sdk.machines.model import (
    BookmarkStep,
    FilterStep,
    ParallelStep,
    PromptStep,
    RunStep,
    SelectStep,
    Step,
    WaitStep,
)

KIND = {
    RunStep: "run", ParallelStep: "parallel", FilterStep: "filter", SelectStep: "select",
    BookmarkStep: "bookmark", PromptStep: "prompt_user", WaitStep: "wait",
}  # fmt: skip


def now() -> datetime:
    return datetime.now(UTC)


def kind_of(step: Step) -> str:
    return KIND.get(type(step), "delete_unselected")


async def load(
    db: AsyncSession, run_id: uuid.UUID, deps: Deps, *, skip_locked: bool = False
) -> Ctx | None:
    """La ejecución bloqueada (`FOR UPDATE`), o `None` si no existe o la tiene otro."""
    stmt = (
        select(MachineRun).where(MachineRun.id == run_id).with_for_update(skip_locked=skip_locked)
    )
    run = await db.scalar(stmt.execution_options(populate_existing=True))
    if run is None:
        return None
    user = await db.get(User, run.created_by)
    case = await db.get(Case, run.case_id)
    return Ctx(db, run, thaw(run.definition), user, case, deps)


async def plan(ctx: Ctx) -> tuple[StepPlan, ...]:
    """Cada paso de primer nivel, con los motivos de confirmación según los transforms y las
    claves de ahora (una clave opcional puede haberse añadido tras lanzar)."""
    reg = ctx.deps.registry
    optional = set()
    for s in ctx.defn.steps:
        for b in (
            (s,) if isinstance(s, RunStep) else s.branches if isinstance(s, ParallelStep) else ()
        ):
            spec = reg.get(b.transform)
            if spec is not None and spec.optional_api_key:
                optional.add(spec.optional_api_key)
    with_key = await key_sources(ctx.db, ctx.run.created_by, optional)
    out = []
    for s in ctx.defn.steps:
        reasons: dict[str, None] = {}
        branches = (
            (s,) if isinstance(s, RunStep) else s.branches if isinstance(s, ParallelStep) else ()
        )
        for b in branches:
            spec = reg.get(b.transform)
            reasons.update(dict.fromkeys(confirm_reasons(spec, with_key) if spec else []))
        out.append(
            StepPlan(
                kind_of(s),
                tuple(reasons),
                text=s.text if isinstance(s, PromptStep) else "",
                timeout=s.timeout if isinstance(s, PromptStep) else 0,
                seconds=s.seconds if isinstance(s, WaitStep) else 0,
            )
        )
    return tuple(out)


async def in_step(db: AsyncSession, run: MachineRun) -> bool:
    found = await db.scalar(
        select(MachineRunStep.seq)
        .where(
            MachineRunStep.run_id == run.id,
            MachineRunStep.seq == run.step_seq,
            MachineRunStep.status == "running",
        )
        .limit(1)
    )
    return found is not None


async def to_state(ctx: Ctx) -> RunState:
    r = ctx.run
    return RunState(
        status=r.status,
        step_index=r.step_index,
        step_seq=r.step_seq,
        deadline_at=r.deadline_at,
        plan=await plan(ctx),
        max_entities=ctx.defn.max_entities,
        pause_requested=r.pause_requested,
        confirmed=r.confirmed,
        in_step=await in_step(ctx.db, r),
        resume_at=r.resume_at,
        prompt=r.prompt,
        error=r.error,
    )


def public_prompt(
    prompt: Any, definition: Any = None, step_index: int = 0
) -> dict[str, Any] | None:
    """Lo que ve el cliente de la pregunta. `next_step` sale de la definición congelada de la
    ejecución (la que se va a ejecutar), nunca de la definición editable de la machine."""
    if not prompt:
        return None
    keys = ("prompt_id", "text", "expires_at", "implicit", "reasons")
    out = {k: prompt.get(k) for k in keys}
    steps = (definition or {}).get("steps") or []
    index = step_index if prompt.get("implicit") else step_index + 1
    out["next_step"] = {"index": index, "step": steps[index]} if 0 <= index < len(steps) else None
    return out


def notify(ctx: Ctx, kind: str, **extra: Any) -> None:
    r = ctx.run
    payload = {
        "graph_id": str(r.graph_id), "case_id": str(r.case_id), "machine_run_id": str(r.id),
        "machine_ref": r.machine_ref,
        **extra,
    }  # fmt: skip
    ctx.db.add(Notification(user_id=r.created_by, kind=kind, payload=payload))


async def start_step(ctx: Ctx, index: int, seq: int) -> Event | None:
    step = ctx.defn.steps[index]
    if isinstance(step, RunStep | ParallelStep):
        return await steps_run.start(ctx, step, index, seq)
    if isinstance(step, FilterStep | SelectStep):
        return await steps_select.run_choose(ctx, step, index, seq)
    if isinstance(step, BookmarkStep):
        return await steps_misc.run_bookmark(ctx, step, index, seq)
    if isinstance(step, PromptStep | WaitStep):
        steps_misc.start_waiting(ctx, kind_of(step), index, seq)
        return None
    return await steps_misc.run_delete(ctx, index, seq)


async def cancel_children(ctx: Ctx) -> None:
    rows = await ctx.db.scalars(
        select(TransformRun).where(
            TransformRun.machine_run_id == ctx.run.id,
            TransformRun.status.in_(("queued", "running")),
        )
    )
    for tr in rows.all():
        ctx.deps.out.removed += await cancel_run(ctx.db, ctx.deps.redis, tr)


async def execute(ctx: Ctx, action: Action) -> Event | None:
    match action:
        case StartStep():
            return await start_step(ctx, action.index, action.seq)
        case FinishStep():
            step = ctx.defn.steps[action.index]
            if isinstance(step, RunStep | ParallelStep):
                return await steps_run.finish(ctx, action.seq)
            return await steps_run.finish_waiting(ctx, action.seq)
        case Ask():
            ctx.deps.out.emit(
                {
                    "type": "prompt",
                    "prompt": public_prompt(action.prompt, ctx.run.definition, ctx.run.step_index),
                }
            )
            notify(ctx, "prompt_pending")
        case Emit():
            ctx.deps.out.emit(dict(action.event))
        case CancelChildren():
            await cancel_children(ctx)
        case Failed():
            username = ctx.user.username if ctx.user else "?"
            record(
                ctx.db, actor=username, actor_kind="machine", action="machine.failed",
                case_id=ctx.run.case_id, target=ctx.run.machine_ref,
                details={"machine_run_id": str(ctx.run.id), "code": action.code,
                         "step_index": ctx.run.step_index},
            )  # fmt: skip
            notify(ctx, "machine_failed", reason=action.code)
    return None


def save(ctx: Ctx, s: RunState, before: tuple[str, int, int]) -> None:
    r = ctx.run
    changed = before != (s.status, s.step_index, s.step_seq)
    r.status, r.step_index, r.step_seq = s.status, s.step_index, s.step_seq
    r.pause_requested, r.prompt, r.resume_at = (
        s.pause_requested,
        dict(s.prompt or {}) or None,
        s.resume_at,
    )
    r.error = dict(s.error) if s.error else None
    r.updated_at = now()
    if s.status in TERMINAL and r.finished_at is None:
        r.finished_at = r.updated_at
    if changed:
        ev = {
            "type": "status",
            "status": s.status,
            "step_index": s.step_index,
            "step_seq": s.step_seq,
        }
        events = ctx.deps.out.events
        at = next((i for i, e in enumerate(events) if e.get("type") in FINAL_EVENTS), len(events))
        events.insert(at, ev)


async def drive(ctx: Ctx, first: Event, *, perm: str | None = None) -> RunState:
    """Aplica `first` y los eventos que salgan de sus acciones; guarda el estado final."""
    state = await to_state(ctx)
    before = (state.status, state.step_index, state.step_seq)
    pending: list[Event] = [first]
    enqueue = False
    while pending:
        ev = pending.pop(0)
        if isinstance(ev, StepDone):
            ev = replace(ev, perm=perm)
        state, actions = engine.step(state, ev)
        # el ejecutor lee la fila: que vea el paso y el contador ya movidos
        ctx.run.step_index, ctx.run.step_seq = state.step_index, state.step_seq
        for action in actions:
            if isinstance(action, Enqueue):
                enqueue = True
            elif (nxt := await execute(ctx, action)) is not None:
                pending.append(nxt)
    if enqueue and state.status not in TERMINAL:
        ctx.deps.out.advance = state.step_seq
    save(ctx, state, before)
    return state


async def check_author(ctx: Ctx) -> str | None:
    return await author_problem(ctx.db, ctx.user, ctx.case)


async def flush(out: Outbox, run_id: uuid.UUID, pool: Any, *, tag: str = "") -> None:
    """Tras el `commit`: eventos, jobs de las hijas, cancelados fuera de arq y siguiente avance."""
    removed = set(out.removed)
    jobs = [j for j in out.jobs if j not in removed]
    if jobs:
        await queue.enqueue(pool, jobs)
    if removed:
        await queue.remove(pool, removed)
    for event in out.events:
        await publish(pool, run_id, event)
    if out.advance is not None:
        await enqueue_advance(pool, run_id, out.advance, tag)
