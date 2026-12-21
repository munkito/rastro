"""`load_machine`: YAML seguro → JSON Schema → `MachineDef` (F5-PLAN §2.2).

Cada problema lleva su ruta, línea, columna (de las marcas de PyYAML), código estable y un
mensaje en español. No mira transforms ni catálogo: eso es `validate.validate_machine`.
"""

import math
from collections.abc import Iterator
from itertools import islice
from typing import Any, cast

from jsonschema import ValidationError

from rastro_sdk.machines.model import (
    DEFAULT_MAX_ENTITIES,
    DEFAULT_PROMPT_TIMEOUT,
    MAX_INPUTS,
    MAX_MACHINE_BYTES,
    MAX_PROBLEMS,
    MAX_STEPS,
    STEP_KINDS,
    BookmarkStep,
    DeleteUnselectedStep,
    FilterStep,
    MachineDef,
    MachineError,
    ParallelStep,
    Problem,
    PromptStep,
    RunStep,
    SelectStep,
    Step,
    Trigger,
    WaitStep,
    locate,
)
from rastro_sdk.safe_yaml import NodeMark, SafeYamlError, parse_with_marks
from rastro_sdk.schemas import validator

CUSTOM_SOURCE = "custom"
_TYPES = {
    "string": "texto", "integer": "un entero", "number": "un número", "boolean": "un booleano",
    "object": "un mapa", "array": "una lista", "null": "nulo",
}  # fmt: skip


def _path(parts: Any) -> str:
    return "/".join(str(p).replace("~", "~0").replace("/", "~1") for p in parts)


def _show(value: Any) -> str:
    return str(value)[:60]


def _message(err: ValidationError) -> tuple[str, str]:
    """Código genérico y mensaje en español de un error del schema."""
    v, val = str(err.validator), cast(Any, err.validator_value)
    if v == "type":
        kinds: list[str] = [val] if isinstance(val, str) else list(val)
        return "wrong_type", "debe ser " + " o ".join(_TYPES.get(k, k) for k in kinds)
    if v == "enum":
        return "invalid_value", "debe ser uno de: " + ", ".join(_show(x) for x in val)
    if v == "const":
        return "invalid_value", f"debe ser {_show(val).lower()}"
    if v == "pattern":
        return "invalid_value", f"«{_show(err.instance)}» no tiene el formato esperado"
    if v in ("minLength", "minItems", "minProperties"):
        return "too_short", "no puede estar vacío" if val == 1 else f"necesita al menos {val}"
    if v == "maxLength":
        return "too_long", f"pasa de {val} caracteres"
    if v in ("maxItems", "maxProperties"):
        return "too_long", f"pasa de {val} elementos"
    if v == "minimum":
        return "out_of_range", f"debe ser como mínimo {val}"
    if v == "maximum":
        return "out_of_range", f"debe ser como máximo {val}"
    if v == "uniqueItems":
        return "invalid_value", "tiene elementos repetidos"
    if v == "oneOf":
        names = ", ".join(STEP_KINDS)
        return "invalid_step", f"un paso debe tener exactamente una de estas claves: {names}"
    if v == "not":
        return "nested_parallel", "no se puede anidar un parallel dentro de otro"
    return "invalid_value", "valor no válido"


class _Locator:
    def __init__(self, marks: dict[str, NodeMark]) -> None:
        self.marks = marks

    def problem(self, path: str, code: str, message: str, *, key: bool = False) -> Problem:
        line, col = locate(self.marks, path, key=key)
        return Problem(path, line, col, code, message)


def _schema_problems(data: Any, loc: _Locator) -> list[Problem]:
    out: list[Problem] = []
    missing: set[tuple[str, str]] = set()  # jsonschema da un `required` por cada clave que falta
    # tope: un documento de 64 KiB puede dar decenas de miles de errores
    for err in islice(validator("machine").iter_errors(data), MAX_PROBLEMS * 4):
        path = _path(err.absolute_path)
        prefix = f"{path}/" if path else ""
        if err.validator == "additionalProperties" and isinstance(err.instance, dict):
            known = err.schema.get("properties", {})
            for k in err.instance:
                if k not in known:
                    msg = f"clave desconocida «{_show(k)}»"
                    out.append(loc.problem(prefix + _path([k]), "unknown_key", msg, key=True))
            continue
        if err.validator == "required" and isinstance(err.instance, dict):
            for k in err.validator_value:
                if k not in err.instance and (path, k) not in missing:
                    missing.add((path, k))
                    out.append(loc.problem(path, "missing_key", f"falta la clave «{k}»"))
            continue
        code, msg = _message(err)
        code = err.schema.get("x-codes", {}).get(err.validator, code)
        out.append(loc.problem(path, code, msg))
    return _drop_under_invalid(out)[:MAX_PROBLEMS]


def _drop_under_invalid(out: list[Problem]) -> list[Problem]:
    """Quita los problemas de dentro de un paso inválido (ya se dijo que el paso entero lo es).
    Lineal: mira los prefijos de cada ruta contra un conjunto."""
    bad_steps = {p.path for p in out if p.code == "invalid_step"}
    if not bad_steps:
        return out
    return [p for p in out if p.code == "invalid_step" or not _inside(p.path, bad_steps)]


def _inside(path: str, roots: set[str]) -> bool:
    if path in roots:
        return True
    pos = path.find("/")
    while pos != -1:
        if path[:pos] in roots:
            return True
        pos = path.find("/", pos + 1)
    return False


def _size_problems(data: Any, loc: _Locator) -> list[Problem]:
    """Listas desmesuradas, antes de jsonschema (`uniqueItems` y cada paso cuestan mucho).
    Cada paso cuenta al menos uno de `MAX_STEPS`; entre 51 y el doble sigue cargando para que
    `validate_machine` dé el `too_many_steps` de siempre con el recuento real."""
    if not isinstance(data, dict):
        return []
    out: list[Problem] = []
    steps, inputs = data.get("steps"), data.get("input")
    if isinstance(steps, list) and len(steps) > 2 * MAX_STEPS:
        msg = f"tiene {len(steps)} pasos (máximo {MAX_STEPS})"
        out.append(loc.problem("steps", "too_many_steps", msg))
    if isinstance(inputs, list) and len(inputs) > MAX_INPUTS:
        out.append(loc.problem("input", "too_long", f"pasa de {MAX_INPUTS} elementos"))
    return out


def _non_finite(data: Any) -> Iterator[str]:
    """Rutas con `.nan` o `.inf` (no caben en JSON ni se comparan)."""
    stack: list[tuple[str, Any]] = [("", data)]
    while stack:
        path, value = stack.pop()
        prefix = f"{path}/" if path else ""
        if isinstance(value, float) and not math.isfinite(value):
            yield path
        elif isinstance(value, dict):
            stack.extend((prefix + _path([k]), v) for k, v in value.items())
        elif isinstance(value, list):
            stack.extend((f"{prefix}{i}", v) for i, v in enumerate(value))


def _id_problems(data: dict[str, Any], source: str, loc: _Locator) -> list[Problem]:
    mid = data.get("id")
    if mid is None:
        if source == CUSTOM_SOURCE:
            return []
        return [loc.problem("", "missing_key", "falta la clave «id»")]
    if not str(mid).startswith(f"{source}."):
        msg = f"el id debe empezar por «{source}.»"
        return [loc.problem("id", "id_namespace", msg)]
    return []


def _run(raw: dict[str, Any]) -> RunStep:
    limit = raw.get("limit")
    return RunStep(
        transform=raw["run"],
        limit=int(limit) if limit is not None else None,
        settings=dict(raw.get("settings") or {}),
        name=raw.get("name"),
    )


def _step(raw: dict[str, Any]) -> Step:
    kind = next(k for k in STEP_KINDS if k in raw)
    body = raw[kind]
    if kind == "run":
        return _run(raw)
    if kind == "parallel":
        return ParallelStep(tuple(_run(b) for b in body))
    if kind == "filter":
        return FilterStep(type=body.get("type"), where=body.get("where"))
    if kind == "select":
        return SelectStep(body.get("type"), body.get("where"), body.get("bookmark"))
    if kind == "bookmark":
        return BookmarkStep(body)
    if kind == "delete_unselected":
        return DeleteUnselectedStep()
    if kind == "prompt_user":
        if isinstance(body, str):
            return PromptStep(body)
        return PromptStep(body["text"], int(body.get("timeout", DEFAULT_PROMPT_TIMEOUT)))
    return WaitStep(int(body))


def _build(data: dict[str, Any], marks: dict[str, NodeMark]) -> MachineDef:
    inputs = data["input"]
    return MachineDef(
        id=str(data.get("id", "")),
        display_name=data["display_name"],
        display_name_en=data.get("display_name_en"),
        description=data.get("description", ""),
        inputs=(inputs,) if isinstance(inputs, str) else tuple(inputs),
        max_entities=int(data.get("max_entities", DEFAULT_MAX_ENTITIES)),
        steps=tuple(_step(s) for s in data["steps"]),
        triggers=tuple(
            Trigger(t["when"], t["run"], int(t["limit"]) if "limit" in t else None)
            for t in data.get("triggers", [])
        ),
        schedule=data.get("schedule"),
        raw=data,
        marks=marks,
    )


def machine_from_data(data: dict[str, Any]) -> MachineDef:
    """`MachineDef` de un documento que ya pasó `load_machine` (la definición congelada de una
    ejecución o la guardada de una machine propia). No vuelve a validar y no tiene marcas."""
    return _build(data, {})


def load_machine(text: str | bytes, *, source: str) -> MachineDef:
    """Carga y comprueba la forma de una machine. Lanza `MachineError` con todos los problemas.

    `source` es el id del paquete dueño (`core`), cuyo prefijo debe llevar el `id`, o `"custom"`
    para una machine propia, en la que el `id` puede faltar (lo asigna el servidor).
    """
    raw = text.encode("utf-8", "surrogatepass") if isinstance(text, str) else text
    if len(raw) > MAX_MACHINE_BYTES:
        msg = f"la machine pesa más de {MAX_MACHINE_BYTES // 1024} KiB"
        raise MachineError([Problem("", 1, 1, "too_large", msg)])
    try:
        decoded = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise MachineError([Problem("", 1, 1, "encoding", "no está en UTF-8")]) from None
    if "\x00" in decoded:
        raise MachineError([Problem("", 1, 1, "encoding", "contiene el carácter nulo")])
    try:
        doc = parse_with_marks(decoded)
    except SafeYamlError as exc:
        raise MachineError([Problem("", exc.line, exc.col, exc.code, exc.message)]) from None
    loc = _Locator(doc.marks)
    if big := _size_problems(doc.data, loc):
        raise MachineError(big)
    problems = _schema_problems(doc.data, loc)
    problems += [loc.problem(p, "invalid_value", "número no finito") for p in _non_finite(doc.data)]
    if isinstance(doc.data, dict):
        problems += _id_problems(doc.data, source, loc)
    if problems:
        raise MachineError(sorted(problems, key=lambda p: (p.line, p.col, p.path, p.code)))
    return _build(doc.data, doc.marks)
