"""Lectura segura de YAML no confiable (paquetes instalables y machines).

- Sin alias: un `*ancla` repetido multiplica la memoria (bomba de alias).
- Anidamiento acotado, medido sobre los eventos del analizador, sin recursión (el cargador en C no
  comprueba la pila de Python).
- Solo etiquetas seguras (`SafeLoader`), claves de texto, sin claves repetidas ni de fusión (`<<`).

`parse_with_marks` devuelve además la posición (línea y columna, desde 1) de cada ruta del
documento (`steps/0/run`), para que los problemas de una machine digan dónde están.
"""

from dataclasses import dataclass
from typing import Any

import yaml

# Con libyaml (C) es mucho más rápido; sin él, el cargador en Python puro.
YAML_LOADER: type = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
MAX_YAML_DEPTH = 64
_STARTS = (yaml.MappingStartEvent, yaml.SequenceStartEvent)
_ENDS = (yaml.MappingEndEvent, yaml.SequenceEndEvent)
_STR_TAG = "tag:yaml.org,2002:str"
_MERGE_TAG = "tag:yaml.org,2002:merge"


class SafeYamlError(ValueError):
    """YAML rechazado. `code`: `yaml_alias`, `yaml_depth`, `duplicate_key` o `yaml_syntax`."""

    def __init__(self, code: str, message: str, line: int = 1, col: int = 1) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.line = line
        self.col = col


@dataclass(frozen=True)
class NodeMark:
    """Dónde está una ruta: su valor (`line`, `col`) y, en un mapa, su clave (`key_*`).

    `offset` es lo que hay que sumar a `col` para llegar al primer carácter del texto de un
    escalar de una línea (0 sin comillas, 1 con ellas), o `None` si la posición de un carácter
    dentro del valor no se puede calcular con exactitud (escapes, bloques, varias líneas).
    """

    line: int
    col: int
    key_line: int
    key_col: int
    offset: int | None = None


@dataclass(frozen=True)
class MarkedDoc:
    data: Any
    marks: dict[str, NodeMark]


def _pos(mark: Any) -> tuple[int, int]:
    return (int(mark.line) + 1, int(mark.column) + 1) if mark is not None else (1, 1)


def check_shape(text: str, *, max_depth: int = MAX_YAML_DEPTH) -> None:
    """Rechaza alias y exceso de anidamiento mirando solo los eventos: no construye nada."""
    depth = 0
    try:
        for event in yaml.parse(text, Loader=YAML_LOADER):
            if isinstance(event, yaml.AliasEvent):
                line, col = _pos(event.start_mark)
                msg = "el YAML usa alias (*ancla), no permitidos"
                raise SafeYamlError("yaml_alias", msg, line, col)
            if isinstance(event, _STARTS):
                depth += 1
                if depth > max_depth:
                    line, col = _pos(event.start_mark)
                    raise SafeYamlError(
                        "yaml_depth", f"demasiado anidado (máximo {max_depth} niveles)", line, col
                    )
            elif isinstance(event, _ENDS):
                depth -= 1
    except yaml.YAMLError as exc:
        raise _syntax(exc) from None


def _syntax(exc: yaml.YAMLError) -> SafeYamlError:
    mark = getattr(exc, "problem_mark", None) or getattr(exc, "context_mark", None)
    line, col = _pos(mark)
    detail = getattr(exc, "problem", None) or (str(exc).splitlines() or [type(exc).__name__])[0]
    if "nesting depth" in str(detail):  # libyaml corta antes por su cuenta (1.000 niveles)
        return SafeYamlError("yaml_depth", "demasiado anidado", line, col)
    return SafeYamlError("yaml_syntax", f"YAML ilegible: {str(detail)[:200]}", line, col)


def _escape(key: str) -> str:
    return key.replace("~", "~0").replace("/", "~1")


def _offset(lines: list[str], node: yaml.Node) -> int | None:
    start, end = node.start_mark, node.end_mark
    if not isinstance(node, yaml.ScalarNode) or start.line != end.line or start.line >= len(lines):
        return None
    raw = lines[start.line][start.column : end.column]
    if node.style in (None, "") and raw == node.value:  # sin comillas ("" con libyaml)
        return 0
    if node.style in ("'", '"') and raw[1:-1] == node.value and "\\" not in raw:
        return 1
    return None


def _walk(root: yaml.Node, text: str) -> dict[str, NodeMark]:
    """Posición de cada ruta, sin recursión. Rechaza claves repetidas, de fusión o no de texto."""
    lines = text.splitlines()
    line, col = _pos(root.start_mark)
    marks = {"": NodeMark(line, col, line, col, _offset(lines, root))}
    stack: list[tuple[str, yaml.Node]] = [("", root)]
    while stack:
        path, node = stack.pop()
        prefix = f"{path}/" if path else ""
        if isinstance(node, yaml.SequenceNode):
            for i, item in enumerate(node.value):
                line, col = _pos(item.start_mark)
                marks[f"{prefix}{i}"] = NodeMark(line, col, line, col, _offset(lines, item))
                stack.append((f"{prefix}{i}", item))
        elif isinstance(node, yaml.MappingNode):
            seen: set[str] = set()
            for key, value in node.value:
                kline, kcol = _pos(key.start_mark)
                if key.tag == _MERGE_TAG:
                    msg = "claves de fusión («<<») no permitidas"
                    raise SafeYamlError("yaml_syntax", msg, kline, kcol)
                if not isinstance(key, yaml.ScalarNode) or key.tag != _STR_TAG:
                    raise SafeYamlError("yaml_syntax", "las claves deben ser texto", kline, kcol)
                if key.value in seen:
                    raise SafeYamlError(
                        "duplicate_key", f"clave repetida «{key.value[:100]}»", kline, kcol
                    )
                seen.add(key.value)
                child = f"{prefix}{_escape(key.value)}"
                line, col = _pos(value.start_mark)
                marks[child] = NodeMark(line, col, kline, kcol, _offset(lines, value))
                stack.append((child, value))
    return marks


def parse_with_marks(text: str, *, max_depth: int = MAX_YAML_DEPTH) -> MarkedDoc:
    """Un documento YAML seguro con la posición de cada ruta. Lanza `SafeYamlError`."""
    check_shape(text, max_depth=max_depth)
    marks = _marks(text)
    return MarkedDoc(_load(text), marks)


def _marks(text: str) -> dict[str, NodeMark]:
    try:
        node = yaml.compose(text, Loader=YAML_LOADER)
    except yaml.YAMLError as exc:
        raise _syntax(exc) from None
    return _walk(node, text) if node is not None else {}


def _load(text: str) -> Any:
    try:
        return yaml.load(text, Loader=YAML_LOADER)  # noqa: S506 - SafeLoader, ya sin alias
    except yaml.YAMLError as exc:
        raise _syntax(exc) from None
    except (ValueError, TypeError, OverflowError, KeyError, AttributeError, IndexError) as exc:
        # un constructor de etiqueta explícita que falla (`!!timestamp x`, `!!bool maybe`, fecha
        # imposible, `!!binary` corrupto): PyYAML no los envuelve en `YAMLError`
        raise SafeYamlError("yaml_syntax", f"YAML ilegible: {str(exc)[:200]}") from None


def safe_load(text: str, *, max_depth: int = MAX_YAML_DEPTH) -> Any:
    """Solo los datos, con las mismas reglas que `parse_with_marks` (sin devolver posiciones)."""
    return parse_with_marks(text, max_depth=max_depth).data
