"""Contrato de una machine (F5-PLAN §1, §2.2): definición, pasos y problemas.

Todo es inmutable. `MachineDef.raw` guarda el documento tal como se validó (lo que se congela,
con su SHA-256, al lanzar). `MachineDef.marks` da la línea y columna de cada ruta del YAML
(`steps/0/run`) para situar los problemas.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from rastro_sdk.safe_yaml import NodeMark

if TYPE_CHECKING:
    from rastro_sdk.transform import TransformSpec

# La API los importa de aquí (`core/transforms/runs.py` y `core/graph/model.py`): una sola fuente.
LIMITS = (12, 50, 256, 1000, 10000)
BOOKMARK_COLORS = ("red", "orange", "yellow", "green", "blue", "purple")
STEP_KINDS = (
    "run", "parallel", "filter", "select", "bookmark", "delete_unselected", "prompt_user", "wait",
)  # fmt: skip
MAX_MACHINE_BYTES = 64 * 1024
MAX_STEPS = 50  # contando las ramas de `parallel`
MAX_BRANCHES = 8
MAX_INPUTS = 16  # `input` como lista (maxItems del schema)
MAX_PROBLEMS = 200  # los que devuelve `load_machine` como mucho
MAX_WAIT_SECONDS = 300
MAX_WAIT_TOTAL = 30 * 60
DEFAULT_MAX_ENTITIES = 5000
MAX_ENTITIES = 10000
DEFAULT_PROMPT_TIMEOUT = 3600
# Problemas que no impiden guardar: la machine queda «no disponible» (F5-02).
NON_BLOCKING = frozenset({"disabled_transform"})


@dataclass(frozen=True)
class Problem:
    """Un problema de una machine, situado en el YAML (línea y columna desde 1)."""

    path: str  # `steps/2/filter/where`; "" es la raíz
    line: int
    col: int
    code: str
    message: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "line": self.line,
            "col": self.col,
            "code": self.code,
            "message": self.message,
        }


class MachineError(ValueError):
    """La machine no se puede cargar. `problems` trae todos los encontrados."""

    def __init__(self, problems: list[Problem]) -> None:
        super().__init__("; ".join(f"{p.line}:{p.col} {p.code}: {p.message}" for p in problems))
        self.problems = problems


@dataclass(frozen=True)
class RunStep:
    transform: str
    limit: int | None = None
    settings: Mapping[str, Any] = field(default_factory=dict)
    name: str | None = None


@dataclass(frozen=True)
class ParallelStep:
    branches: tuple[RunStep, ...]


@dataclass(frozen=True)
class FilterStep:
    type: str | None = None
    where: str | None = None


@dataclass(frozen=True)
class SelectStep:
    type: str | None = None
    where: str | None = None
    bookmark: str | None = None


@dataclass(frozen=True)
class BookmarkStep:
    color: str


@dataclass(frozen=True)
class DeleteUnselectedStep:
    pass


@dataclass(frozen=True)
class PromptStep:
    text: str
    timeout: int = DEFAULT_PROMPT_TIMEOUT


@dataclass(frozen=True)
class WaitStep:
    seconds: int


Step = (
    RunStep | ParallelStep | FilterStep | SelectStep | BookmarkStep | DeleteUnselectedStep
    | PromptStep | WaitStep
)  # fmt: skip


@dataclass(frozen=True)
class Trigger:
    when: str
    run: str
    limit: int | None = None


@dataclass(frozen=True)
class MachineDef:
    id: str  # "" en una machine propia sin id: lo asigna el servidor (`custom.<uuid>`)
    display_name: str
    display_name_en: str | None
    description: str
    inputs: tuple[str, ...]
    max_entities: int
    steps: tuple[Step, ...]
    triggers: tuple[Trigger, ...] = ()
    schedule: str | None = None
    raw: Mapping[str, Any] = field(default_factory=dict, compare=False, repr=False)
    marks: Mapping[str, NodeMark] = field(default_factory=dict, compare=False, repr=False)

    def where(self, path: str, *, key: bool = False) -> tuple[int, int]:
        """Línea y columna de una ruta (o de su clave), o de su antepasado más cercano."""
        return locate(self.marks, path, key=key)


@dataclass(frozen=True)
class TransformInfo:
    """Lo que el validador necesita de un transform (local, remoto o TRX)."""

    inputs: tuple[str, ...]
    settings: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    enabled: bool = True
    requires_api_key: str | None = None
    optional_api_key: str | None = None
    personal_data: bool = False
    disclaimer: str | None = None

    @classmethod
    def from_spec(cls, spec: "TransformSpec", *, enabled: bool = True) -> "TransformInfo":
        return cls(
            inputs=tuple(spec.inputs),
            settings=spec.settings,
            enabled=enabled,
            requires_api_key=spec.requires_api_key,
            optional_api_key=spec.optional_api_key,
            personal_data=spec.personal_data,
            disclaimer=spec.disclaimer,
        )


def locate(marks: Mapping[str, NodeMark], path: str, *, key: bool = False) -> tuple[int, int]:
    """Posición de `path` en el YAML; si no la tiene, la de su antepasado más cercano."""
    while True:
        mark = marks.get(path)
        if mark is not None:
            return (mark.key_line, mark.key_col) if key else (mark.line, mark.col)
        if not path:
            return 1, 1
        path = path.rsplit("/", 1)[0] if "/" in path else ""


def blocking(problems: list[Problem]) -> list[Problem]:
    """Los problemas que impiden guardar o instalar (todos menos `NON_BLOCKING`)."""
    return [p for p in problems if p.code not in NON_BLOCKING]
