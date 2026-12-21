"""Transición pura de una ejecución de machine: `step(state, event) -> (state, actions)` (F5 · E4).

Sin E/S, sin reloj y sin azar: la hora llega en el evento. Lo que hay que hacer fuera (empezar
o cerrar un paso, publicar, cancelar hijas, encolar) sale como acciones. Los controles que el
estado no admite lanzan `Rejected` (409). Tabla en SYSTEM_DESIGN §2.13 («Concreción de E4»).
Decidido por Claude; revisable.
"""

from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any

from rastro_api.core.machines.state import (
    ACTIVE,
    ADVANCING,
    ERROR_MESSAGES,
    IMPLICIT_TIMEOUT,
    TERMINAL,
    Action,
    Advance,
    Answer,
    Ask,
    Cancel,
    CancelChildren,
    CapacityFull,
    Emit,
    Enqueue,
    Event,
    Failed,
    FinishStep,
    Pause,
    Rejected,
    Resume,
    RunState,
    StartStep,
    StepDone,
    StepFailed,
    Tick,
)

Out = tuple[RunState, list[Action]]


def step(state: RunState, event: Event) -> Out:
    match event:
        case Advance():
            return _advance(state, event)
        case StepDone():
            return _step_done(state, event)
        case StepFailed():
            return fail(state, event.code, event.message)
        case CapacityFull():
            return replace(state, status="waiting_capacity", in_step=False), []
        case Pause():
            return _pause(state)
        case Resume():
            return _resume(state)
        case Cancel():
            return cancel(state, event.code)
        case Answer():
            return _answer(state, event)
        case Tick():
            return _tick(state, event.now)
    raise TypeError(f"evento desconocido: {event!r}")  # pragma: no cover


# --- fin ---------------------------------------------------------------------------------------


def _final(state: RunState, status: str, error: dict[str, str] | None) -> RunState:
    return replace(
        state, status=status, error=error, in_step=False, resume_at=None, prompt=None,
        pause_requested=False,
    )  # fmt: skip


def fail(state: RunState, code: str, message: str | None = None) -> Out:
    if state.status in TERMINAL:
        return state, []
    error = {"code": code, "message": message or ERROR_MESSAGES.get(code, code)}
    return _final(state, "error", error), [
        CancelChildren(),
        Emit({"type": "error", "error": error}),
        Failed(code),
    ]


def cancel(state: RunState, code: str | None = None) -> Out:
    if state.status not in ACTIVE:
        raise Rejected("invalid_state")
    error = {"code": code, "message": ERROR_MESSAGES.get(code, code)} if code else None
    return _final(state, "cancelled", error), [
        CancelChildren(),
        Emit({"type": "cancelled", "error": error}),
    ]


# --- avanzar -----------------------------------------------------------------------------------


def _advance(state: RunState, ev: Advance) -> Out:
    if state.status not in ADVANCING:
        return state, []
    if ev.now >= state.deadline_at:
        return fail(state, "deadline")
    if state.status == "waiting_capacity":
        state = replace(state, status="running", in_step=False)
    if not state.in_step:
        return _start_next(state, ev.now, ev.perm)
    kind = state.plan[state.step_index].kind
    if kind in ("run", "parallel") and ev.children_pending:
        return state, []
    if kind == "wait":
        if state.resume_at is not None and ev.now < state.resume_at:
            return state, []
        state = replace(state, resume_at=None)
    if kind == "prompt_user" and not _answered(state, state.step_index, implicit=False):
        return state, []
    return state, [FinishStep(state.step_index, state.step_seq)]


def _step_done(state: RunState, ev: StepDone) -> Out:
    if state.status in TERMINAL:
        return state, []
    if ev.entities > state.max_entities:
        return fail(state, "max_entities")
    nxt = replace(state, step_index=state.step_index + 1, in_step=False, prompt=None)
    if nxt.status == "waiting_user":  # se cerró una pregunta respondida
        nxt = replace(nxt, status="running")
    return _start_next(nxt, ev.now, ev.perm)


def _answered(state: RunState, index: int, *, implicit: bool) -> bool:
    p = state.prompt
    return (
        p is not None
        and p.get("index") == index
        and bool(p.get("implicit")) == implicit
        and p.get("answered") == "continue"
    )


def _prompt(
    state: RunState, now: datetime, *, seq: int, text: str, timeout: int, reasons: list[str]
) -> dict[str, Any]:
    return {
        "prompt_id": f"{seq}.{state.step_index}",
        "index": state.step_index,
        "text": text,
        "expires_at": (now + timedelta(seconds=timeout)).isoformat(),
        "implicit": bool(reasons),
        "reasons": reasons,
        "answered": None,
    }


def implicit_text(reasons: list[str], index: int) -> str:
    what = {"api_key": "gasta cuota de una clave de API", "personal_data": "trata datos personales"}
    parts = " y ".join(what[r] for r in reasons if r in what)
    return f"El paso {index + 1} {parts}. ¿Continuar?"


def _needs_confirm(state: RunState) -> list[str]:
    i = state.step_index
    reasons = list(state.plan[i].reasons)
    if not reasons or state.confirmed or _answered(state, i, implicit=True):
        return []
    if i > 0 and state.plan[i - 1].kind == "prompt_user":
        return []  # el paso anterior ya preguntó
    return reasons


def _start_next(state: RunState, now: datetime, perm: str | None) -> Out:
    if state.step_index >= len(state.plan):
        return _final(state, "done", None), [Emit({"type": "done", "error": None})]
    if state.pause_requested:
        paused = replace(state, status="paused", pause_requested=False, in_step=False)
        return paused, [Emit({"type": "paused"})]
    if perm is not None:
        return fail(state, perm)
    if reasons := _needs_confirm(state):
        text = implicit_text(reasons, state.step_index)
        prompt = _prompt(
            state, now, seq=state.step_seq, text=text, timeout=IMPLICIT_TIMEOUT, reasons=reasons
        )
        waiting = replace(state, status="waiting_user", in_step=False, prompt=prompt)
        return waiting, [Ask(prompt)]
    plan = state.plan[state.step_index]
    seq = state.step_seq + 1
    started = replace(state, status="running", step_seq=seq, in_step=True, prompt=None)
    start = StartStep(state.step_index, seq)
    if plan.kind == "prompt_user":
        prompt = _prompt(state, now, seq=seq, text=plan.text, timeout=plan.timeout, reasons=[])
        return replace(started, status="waiting_user", prompt=prompt), [start, Ask(prompt)]
    if plan.kind == "wait":
        return replace(started, resume_at=now + timedelta(seconds=plan.seconds)), [start]
    return started, [start]


# --- controles ---------------------------------------------------------------------------------


def _pause(state: RunState) -> Out:
    if state.status == "waiting_capacity":
        return replace(state, status="paused", pause_requested=False), [Emit({"type": "paused"})]
    if state.status not in ("queued", "running", "waiting_user"):
        raise Rejected("invalid_state")
    return replace(state, pause_requested=True), []


def _resume(state: RunState) -> Out:
    if state.status == "paused":
        resumed = replace(state, status="running", pause_requested=False)
        return resumed, [Emit({"type": "resumed"}), Enqueue()]
    if state.pause_requested and state.status in ACTIVE:
        return replace(state, pause_requested=False), [Emit({"type": "resumed"})]
    raise Rejected("invalid_state")


def _answer(state: RunState, ev: Answer) -> Out:
    p = state.prompt
    if state.status != "waiting_user" or p is None or p.get("answered") is not None:
        raise Rejected("invalid_state")
    if p.get("prompt_id") != ev.prompt_id:
        raise Rejected("prompt_mismatch")
    if ev.now >= datetime.fromisoformat(str(p["expires_at"])):
        raise Rejected("prompt_expired")
    if ev.answer == "stop":
        return cancel(state)
    answered = replace(state, status="running", prompt={**p, "answered": "continue"})
    return answered, [Enqueue()]


def _tick(state: RunState, now: datetime) -> Out:
    if state.status in TERMINAL:
        return state, []
    if now >= state.deadline_at:
        return fail(state, "deadline")
    p = state.prompt
    if state.status == "waiting_user" and p is not None:
        if now >= datetime.fromisoformat(str(p["expires_at"])):
            return cancel(state, "prompt_timeout")
        return state, []
    if state.status in ADVANCING:
        return state, [Enqueue()]
    return state, []
