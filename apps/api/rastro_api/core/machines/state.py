"""Estado, eventos y acciones de la máquina de estados de una ejecución de machine (F5 · E4).

Todo es inmutable y sin E/S: `engine.step(state, event)` devuelve el estado nuevo y las acciones,
que ejecuta el adaptador a la BD (`advance.py`) o la API (`control.py`). Ver F5-PLAN §1.2 y
SYSTEM_DESIGN §2.13. Decidido por Claude; revisable.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from rastro_sdk.machines.model import DEFAULT_PROMPT_TIMEOUT

ACTIVE = ("queued", "running", "paused", "waiting_user", "waiting_capacity")
TERMINAL = ("done", "error", "cancelled")
# estados en los que `advance_machine` puede hacer algo
ADVANCING = ("queued", "running", "waiting_capacity")
MAX_JOBS = 5000  # jobs de transform por ejecución (`max_jobs`)
MAX_DURATION = timedelta(hours=24)  # plazo total, esperas y preguntas incluidas (`deadline`)
IMPLICIT_TIMEOUT = DEFAULT_PROMPT_TIMEOUT  # plazo de la pregunta implícita (1 h)
ASYNC_KINDS = ("run", "parallel", "wait", "prompt_user")  # pasos que no acaban en el mismo avance

ERROR_MESSAGES = {
    "max_entities": "la ejecución pasó del tope de entidades (max_entities)",
    "max_jobs": "el paso pasaría del tope de jobs de transform de la ejecución",
    "deadline": "la ejecución pasó del plazo de 24 h",
    "prompt_timeout": "nadie respondió a la pregunta en su plazo",
    "expr_cost": "una expresión pasó del tope de coste",
    "props_too_large": "las propiedades que debía leer el paso pasan del tope por paso",
    "forbidden": "el autor ya no tiene escritura en el caso o está desactivado",
    "legal_basis_required": "el caso está cerrado o con la revisión vencida",
    "case_purged": "el caso se purgó por retención y es de solo lectura",
    "transform_unavailable": "un transform del paso ya no está instalado o habilitado",
    "quota_exceeded": "se agotó la cuota de un transform del paso",
    "api_key_missing": "falta la clave de API de un transform del paso",
    "internal": "error interno al avanzar la ejecución",
}


@dataclass(frozen=True)
class StepPlan:
    """Lo que el motor necesita de cada paso de primer nivel. `reasons`: por qué pide
    confirmación implícita (`api_key`, `personal_data`), calculado con los transforms de ahora."""

    kind: str
    reasons: tuple[str, ...] = ()
    text: str = ""  # prompt_user
    timeout: int = 0  # prompt_user, en segundos
    seconds: int = 0  # wait


@dataclass(frozen=True)
class RunState:
    status: str
    step_index: int  # paso de primer nivel en curso o siguiente
    step_seq: int  # avances que empezaron un paso (idempotencia de advance_machine)
    deadline_at: datetime
    plan: tuple[StepPlan, ...]
    max_entities: int
    pause_requested: bool = False
    confirmed: bool = False
    in_step: bool = False  # el paso `step_index` empezó con `step_seq` y no ha acabado
    resume_at: datetime | None = None
    prompt: Mapping[str, Any] | None = None
    error: Mapping[str, str] | None = None


# --- eventos ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class Advance:
    """El worker avanza. `perm`: código si el autor ya no puede (`forbidden`,
    `legal_basis_required`); `children_pending`: quedan ejecuciones hijas del paso en curso."""

    now: datetime
    perm: str | None = None
    children_pending: bool = False


@dataclass(frozen=True)
class StepDone:
    """El paso en curso acabó; `entities` es el tamaño del alcance S tras él."""

    now: datetime
    entities: int
    perm: str | None = None


@dataclass(frozen=True)
class StepFailed:
    now: datetime
    code: str
    message: str | None = None


@dataclass(frozen=True)
class CapacityFull:
    """El tope de jobs pendientes del usuario no deja lanzar el paso: se espera sin fallar."""

    now: datetime


@dataclass(frozen=True)
class Pause:
    now: datetime


@dataclass(frozen=True)
class Resume:
    now: datetime


@dataclass(frozen=True)
class Cancel:
    now: datetime
    code: str | None = None  # `prompt_timeout` si la cancela el barrido


@dataclass(frozen=True)
class Answer:
    now: datetime
    prompt_id: str
    answer: str  # continue | stop


@dataclass(frozen=True)
class Tick:
    """El barrido: plazos vencidos y avances perdidos."""

    now: datetime


Event = Advance | StepDone | StepFailed | CapacityFull | Pause | Resume | Cancel | Answer | Tick


# --- acciones --------------------------------------------------------------------------------


@dataclass(frozen=True)
class StartStep:
    """Empezar el paso `index` con `seq`; el ejecutor devuelve el evento siguiente o nada."""

    index: int
    seq: int


@dataclass(frozen=True)
class FinishStep:
    """Cerrar el paso en curso (sus hijas terminaron, la espera venció o se respondió)."""

    index: int
    seq: int


@dataclass(frozen=True)
class Ask:
    """Se publicó una pregunta: evento `prompt` y aviso al autor."""

    prompt: Mapping[str, Any]


@dataclass(frozen=True)
class Emit:
    """Evento del WebSocket (`paused`, `resumed`, `done`, `error`, `cancelled`)."""

    event: Mapping[str, Any]


@dataclass(frozen=True)
class CancelChildren:
    pass


@dataclass(frozen=True)
class Enqueue:
    """Encolar `advance_machine` con el `step_seq` del estado resultante."""


@dataclass(frozen=True)
class Failed:
    """La ejecución terminó en error: auditar `machine.failed` y avisar al autor."""

    code: str


Action = StartStep | FinishStep | Ask | Emit | CancelChildren | Enqueue | Failed


class Rejected(Exception):
    """Un control que el estado no admite (409): `invalid_state`, `prompt_mismatch`,
    `prompt_expired`."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code
