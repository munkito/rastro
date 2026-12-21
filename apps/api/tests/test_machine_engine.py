"""Motor puro de una ejecución de machine (F5 · E4): tabla de transiciones con TDD.

`engine.step(state, event) -> (state, actions)` sin E/S: estados, pausa, cancelación, preguntas
(explícitas e implícitas), esperas, plazo, topes y capacidad (F5-10, F5-11, F5-13)."""

from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from rastro_api.core.machines import engine
from rastro_api.core.machines.state import (
    Advance,
    Answer,
    Ask,
    Cancel,
    CancelChildren,
    CapacityFull,
    Emit,
    Enqueue,
    Failed,
    FinishStep,
    Pause,
    Rejected,
    Resume,
    RunState,
    StartStep,
    StepDone,
    StepFailed,
    StepPlan,
    Tick,
)

T0 = datetime(2026, 12, 21, 10, 0, tzinfo=UTC)
RUN = StepPlan("run")
FILTER = StepPlan("filter")
KEYED = StepPlan("run", reasons=("api_key",))
PROMPT = StepPlan("prompt_user", text="¿Seguir?", timeout=600)
WAIT = StepPlan("wait", seconds=30)


def st(*plan: StepPlan, **kw: object) -> RunState:
    base = RunState(
        status="queued",
        step_index=0,
        step_seq=0,
        deadline_at=T0 + timedelta(hours=24),
        plan=plan or (RUN,),
        max_entities=100,
    )
    return replace(base, **kw)  # type: ignore[arg-type]


def kinds(actions: Sequence[object]) -> list[str]:
    return [type(a).__name__ for a in actions]


def emitted(actions: Sequence[object]) -> list[str]:
    return [a.event["type"] for a in actions if isinstance(a, Emit)]


# --- avanzar ---------------------------------------------------------------------------------


def test_queued_empieza_el_primer_paso() -> None:
    s, acts = engine.step(st(RUN, FILTER), Advance(T0))
    assert s.status == "running" and s.step_index == 0 and s.step_seq == 1 and s.in_step
    assert acts == [StartStep(0, 1)]


def test_un_paso_sincrono_sigue_con_el_siguiente() -> None:
    s, acts = engine.step(
        st(FILTER, RUN, step_seq=1, in_step=True, status="running"), StepDone(T0, 5)
    )
    assert s.step_index == 1 and s.step_seq == 2 and s.in_step and acts == [StartStep(1, 2)]


def test_el_ultimo_paso_termina_en_done() -> None:
    s, acts = engine.step(st(RUN, status="running", step_seq=1, in_step=True), StepDone(T0, 3))
    assert s.status == "done" and not s.in_step and s.step_index == 1
    assert emitted(acts) == ["done"]


def test_hijas_pendientes_no_hace_nada() -> None:
    s0 = st(RUN, RUN, status="running", step_seq=1, in_step=True)
    s, acts = engine.step(s0, Advance(T0, children_pending=True))
    assert s == s0 and acts == []


def test_hijas_terminadas_cierra_el_paso() -> None:
    s0 = st(RUN, RUN, status="running", step_seq=1, in_step=True)
    s, acts = engine.step(s0, Advance(T0))
    assert s == s0 and acts == [FinishStep(0, 1)]


@pytest.mark.parametrize("status", ["done", "error", "cancelled", "paused", "waiting_user"])
def test_avanzar_en_estados_sin_avance_no_hace_nada(status: str) -> None:
    s0 = st(RUN, status=status, step_seq=2)
    assert engine.step(s0, Advance(T0)) == (s0, [])


def test_sin_pasos_termina() -> None:
    s, acts = engine.step(st(RUN, step_index=1, status="running"), Advance(T0))
    assert s.status == "done" and emitted(acts) == ["done"]


# --- topes y permisos ------------------------------------------------------------------------


def test_max_entities_al_acabar_el_paso() -> None:
    s, acts = engine.step(
        st(RUN, RUN, status="running", step_seq=1, in_step=True), StepDone(T0, 101)
    )
    assert s.status == "error" and s.error is not None and s.error["code"] == "max_entities"
    assert Failed("max_entities") in acts and CancelChildren() in acts
    assert emitted(acts) == ["error"]


def test_en_el_tope_justo_sigue() -> None:
    s, _ = engine.step(st(RUN, RUN, status="running", step_seq=1, in_step=True), StepDone(T0, 100))
    assert s.status == "running" and s.step_index == 1


def test_plazo_vencido_al_avanzar() -> None:
    s, acts = engine.step(st(RUN, status="running"), Advance(T0 + timedelta(hours=25)))
    assert s.status == "error" and s.error is not None and s.error["code"] == "deadline"
    assert Failed("deadline") in acts


@pytest.mark.parametrize("perm", ["forbidden", "legal_basis_required"])
def test_el_autor_pierde_el_permiso_antes_del_paso(perm: str) -> None:
    s, acts = engine.step(st(RUN, RUN), Advance(T0, perm=perm))
    assert s.status == "error" and s.error is not None and s.error["code"] == perm
    assert not any(isinstance(a, StartStep) for a in acts)


def test_el_permiso_se_comprueba_tambien_entre_pasos() -> None:
    s0 = st(FILTER, RUN, status="running", step_seq=1, in_step=True)
    s, _ = engine.step(s0, StepDone(T0, 1, perm="forbidden"))
    assert s.status == "error" and s.error is not None and s.error["code"] == "forbidden"


def test_un_paso_que_falla() -> None:
    s0 = st(FILTER, status="running", step_seq=1, in_step=True)
    s, acts = engine.step(s0, StepFailed(T0, "expr_cost"))
    assert s.status == "error" and s.error is not None and s.error["code"] == "expr_cost"
    assert Failed("expr_cost") in acts


def test_capacidad_llena_espera_y_luego_reintenta() -> None:
    s0 = st(RUN, status="running", step_seq=1, in_step=True)
    s, acts = engine.step(s0, CapacityFull(T0))
    assert s.status == "waiting_capacity" and not s.in_step and acts == []
    s2, acts2 = engine.step(s, Advance(T0))
    assert s2.status == "running" and s2.in_step and acts2 == [StartStep(0, 2)]


# --- pausa y reanudar ------------------------------------------------------------------------


def test_pausa_cooperativa_deja_acabar_el_paso() -> None:
    s0 = st(RUN, RUN, status="running", step_seq=1, in_step=True)
    s, acts = engine.step(s0, Pause(T0))
    assert s.pause_requested and s.status == "running" and acts == []
    s, acts = engine.step(s, StepDone(T0, 2))
    assert s.status == "paused" and not s.pause_requested and s.step_index == 1
    assert emitted(acts) == ["paused"] and not any(isinstance(a, StartStep) for a in acts)


def test_pausa_mientras_termina_un_hijo() -> None:
    s0 = st(RUN, RUN, status="running", step_seq=1, in_step=True, pause_requested=True)
    s, acts = engine.step(s0, Advance(T0))
    assert acts == [FinishStep(0, 1)]  # el paso en curso se cierra igual
    s, acts = engine.step(s, StepDone(T0, 2))
    assert s.status == "paused" and s.step_index == 1


def test_pausa_en_espera_de_capacidad_es_inmediata() -> None:
    s, acts = engine.step(st(RUN, status="waiting_capacity"), Pause(T0))
    assert s.status == "paused" and emitted(acts) == ["paused"]


def test_reanudar_encola() -> None:
    s, acts = engine.step(st(RUN, RUN, status="paused", step_index=1, step_seq=1), Resume(T0))
    assert s.status == "running" and emitted(acts) == ["resumed"] and Enqueue() in acts


def test_reanudar_antes_de_que_la_pausa_actue_la_retira() -> None:
    s0 = st(RUN, status="running", step_seq=1, in_step=True, pause_requested=True)
    s, acts = engine.step(s0, Resume(T0))
    assert not s.pause_requested and s.status == "running" and emitted(acts) == ["resumed"]


@pytest.mark.parametrize("status", ["queued", "running", "done", "error", "cancelled"])
def test_reanudar_sin_pausa_es_invalid_state(status: str) -> None:
    with pytest.raises(Rejected) as exc:
        engine.step(st(RUN, status=status), Resume(T0))
    assert exc.value.code == "invalid_state"


@pytest.mark.parametrize("status", ["paused", "done", "error", "cancelled"])
def test_pausar_en_estado_que_no_lo_admite(status: str) -> None:
    with pytest.raises(Rejected) as exc:
        engine.step(st(RUN, status=status), Pause(T0))
    assert exc.value.code == "invalid_state"


# --- cancelar ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "status", ["queued", "running", "paused", "waiting_user", "waiting_capacity"]
)
def test_cancelar_en_cualquier_estado_activo(status: str) -> None:
    s, acts = engine.step(st(RUN, status=status, in_step=status == "running"), Cancel(T0))
    assert s.status == "cancelled" and not s.in_step and s.error is None
    assert CancelChildren() in acts and emitted(acts) == ["cancelled"]


@pytest.mark.parametrize("status", ["done", "error", "cancelled"])
def test_cancelar_una_terminada_es_invalid_state(status: str) -> None:
    with pytest.raises(Rejected):
        engine.step(st(RUN, status=status), Cancel(T0))


# --- preguntas -----------------------------------------------------------------------------


def test_prompt_user_espera_respuesta() -> None:
    s, acts = engine.step(st(PROMPT, RUN), Advance(T0))
    assert s.status == "waiting_user" and s.in_step and s.step_seq == 1
    assert s.prompt is not None and s.prompt["text"] == "¿Seguir?" and not s.prompt["implicit"]
    assert s.prompt["expires_at"] == (T0 + timedelta(seconds=600)).isoformat()
    assert kinds(acts) == ["StartStep", "Ask"]


def answered(s: RunState, answer: str = "continue", when: datetime = T0) -> RunState:
    assert s.prompt is not None
    s2, acts = engine.step(s, Answer(when, str(s.prompt["prompt_id"]), answer))
    if answer == "continue":
        assert s2.status == "running" and Enqueue() in acts
    return s2


def test_continuar_cierra_la_pregunta_y_sigue() -> None:
    s, _ = engine.step(st(PROMPT, RUN), Advance(T0))
    s = answered(s)
    s, acts = engine.step(s, Advance(T0))
    assert acts == [FinishStep(0, 1)]
    s, acts = engine.step(s, StepDone(T0, 1))
    assert s.step_index == 1 and s.prompt is None and acts == [StartStep(1, 2)]


def test_detener_cancela() -> None:
    s, _ = engine.step(st(PROMPT, RUN), Advance(T0))
    s = answered(s, "stop")
    assert s.status == "cancelled" and s.error is None


def test_respuesta_con_otro_prompt_id() -> None:
    s, _ = engine.step(st(PROMPT), Advance(T0))
    with pytest.raises(Rejected) as exc:
        engine.step(s, Answer(T0, "otro", "continue"))
    assert exc.value.code == "prompt_mismatch"


def test_respuesta_caducada() -> None:
    s, _ = engine.step(st(PROMPT), Advance(T0))
    assert s.prompt is not None
    with pytest.raises(Rejected) as exc:
        engine.step(s, Answer(T0 + timedelta(seconds=601), str(s.prompt["prompt_id"]), "continue"))
    assert exc.value.code == "prompt_expired"


def test_respuesta_repetida_es_invalid_state() -> None:
    s, _ = engine.step(st(PROMPT), Advance(T0))
    assert s.prompt is not None
    pid = str(s.prompt["prompt_id"])
    s = answered(s)
    with pytest.raises(Rejected) as exc:
        engine.step(s, Answer(T0, pid, "continue"))
    assert exc.value.code == "invalid_state"


def test_respuesta_sin_pregunta_es_invalid_state() -> None:
    with pytest.raises(Rejected):
        engine.step(st(RUN, status="running"), Answer(T0, "x", "continue"))


def test_pregunta_caducada_la_cancela_el_barrido() -> None:
    s, _ = engine.step(st(PROMPT), Advance(T0))
    s2, acts = engine.step(s, Tick(T0 + timedelta(seconds=599)))
    assert s2.status == "waiting_user" and acts == []
    s3, acts = engine.step(s, Tick(T0 + timedelta(seconds=600)))
    assert s3.status == "cancelled" and s3.error is not None
    assert s3.error["code"] == "prompt_timeout" and CancelChildren() in acts


def test_cancelar_en_waiting_user() -> None:
    s, _ = engine.step(st(PROMPT), Advance(T0))
    s, _ = engine.step(s, Cancel(T0))
    assert s.status == "cancelled" and s.prompt is None


# --- confirmación implícita -------------------------------------------------------------------


def test_paso_con_clave_pregunta_antes() -> None:
    s, acts = engine.step(
        st(FILTER, KEYED, status="running", step_seq=1, in_step=True), StepDone(T0, 1)
    )
    assert s.status == "waiting_user" and not s.in_step and s.step_index == 1 and s.step_seq == 1
    assert s.prompt is not None and s.prompt["implicit"] and s.prompt["reasons"] == ["api_key"]
    assert kinds(acts) == ["Ask"]
    s = answered(s)
    s, acts = engine.step(s, Advance(T0))
    assert acts == [StartStep(1, 2)] and s.prompt is None


def test_confirmado_al_lanzar_no_pregunta() -> None:
    _s, acts = engine.step(st(KEYED, confirmed=True), Advance(T0))
    assert acts == [StartStep(0, 1)]


def test_tras_un_prompt_user_no_vuelve_a_preguntar() -> None:
    s, _ = engine.step(st(PROMPT, KEYED), Advance(T0))
    s = answered(s)
    s, _ = engine.step(s, Advance(T0))
    s, acts = engine.step(s, StepDone(T0, 1))
    assert acts == [StartStep(1, 2)] and s.status == "running"


def test_detener_la_implicita_cancela_sin_lanzar() -> None:
    s, _ = engine.step(st(KEYED), Advance(T0))
    s = answered(s, "stop")
    assert s.status == "cancelled"


# --- esperas -----------------------------------------------------------------------------------


def test_wait_fija_resume_at_y_sigue_al_vencer() -> None:
    s, acts = engine.step(st(WAIT, RUN), Advance(T0))
    assert s.status == "running" and s.in_step and s.resume_at == T0 + timedelta(seconds=30)
    assert acts == [StartStep(0, 1)]
    s2, acts2 = engine.step(s, Advance(T0 + timedelta(seconds=29)))
    assert s2 == s and acts2 == []
    s3, acts3 = engine.step(s, Advance(T0 + timedelta(seconds=30)))
    assert acts3 == [FinishStep(0, 1)] and s3.resume_at is None


# --- barrido -----------------------------------------------------------------------------------


@pytest.mark.parametrize("status", ["queued", "running", "waiting_capacity"])
def test_el_barrido_encola_las_que_pueden_avanzar(status: str) -> None:
    s0 = st(RUN, status=status)
    assert engine.step(s0, Tick(T0)) == (s0, [Enqueue()])


@pytest.mark.parametrize("status", ["paused", "done", "error", "cancelled"])
def test_el_barrido_no_toca_las_paradas(status: str) -> None:
    s0 = st(RUN, status=status)
    assert engine.step(s0, Tick(T0)) == (s0, [])


@pytest.mark.parametrize("status", ["paused", "waiting_user", "running"])
def test_el_barrido_cierra_las_que_pasan_del_plazo(status: str) -> None:
    s, acts = engine.step(st(RUN, status=status), Tick(T0 + timedelta(hours=24)))
    assert s.status == "error" and s.error is not None and s.error["code"] == "deadline"
    assert Failed("deadline") in acts


def test_ask_lleva_la_pregunta() -> None:
    s, acts = engine.step(st(PROMPT), Advance(T0))
    ask = next(a for a in acts if isinstance(a, Ask))
    assert ask.prompt == s.prompt
