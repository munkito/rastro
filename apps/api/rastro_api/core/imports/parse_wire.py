"""Lo que lee un importador, de un proceso a otro: `ParsedGraph` en JSON Lines (F8 · D4).

Nunca pickle: el hijo analiza un fichero hostil y lo que escribe no se ejecuta al leerlo. Cada
línea es un objeto con `k` (qué es) y sus campos:

- `e` entidad, `l` enlace, `w` aviso, `s` fila saltada, `t` tipo que trae el fichero,
- `v` evidencia (`sha` y `b64`, el cuerpo en base64),
- `x` error del análisis (`kind`: `format` con `code` y `message`, `crash` con `type`, `memory`).

El padre lo lee con `decode`, que solo admite los campos de cada clase y sus tipos básicos: una
línea que no encaja es `BadOutput`. Los valores que JSON no representa se pasan como texto.

El padre es el worker, compartido por todos: `decode` corta en cuanto lo leído pasa de un
presupuesto (`WireLimit`, escaneo de F8: F1 y F27): entidades y enlaces (los topes del SDK),
caracteres por línea y en total, elementos (propiedades con lo anidado, procedencia, filas
saltadas), bytes de evidencias y tipos. Los nombres de propiedad repetidos se comparten.
"""

import base64
import binascii
import json
from collections.abc import Iterable, Iterator
from dataclasses import asdict, fields
from typing import Any

from rastro_sdk import formats
from rastro_sdk.formats import ParsedEntity, ParsedGraph, ParsedLink, Skipped

MAX_ERROR_LINE = 4096  # lo que se lee de una línea de error
MAX_LINE_CHARS = 1024 * 1024  # una entidad, un enlace, un aviso o un tipo
MAX_ITEMS_CHARS = 128 * 1024 * 1024  # todo lo que no es evidencia
MAX_EVIDENCE_BYTES = 64 * 1024 * 1024  # como el tope de la exportación (`export.py`)
MAX_NODES = 2_500_000  # elementos: cada objeto, propiedad (con lo anidado) y procedencia
MAX_TYPES = 2_000  # tipos que trae el fichero
_INTERN_MAX = 100_000  # textos distintos que se comparten (nombres y valores cortos)
_EVIDENCE = '{"k":"v"'


class BadOutput(Exception):
    """La salida del hijo no es un `ParsedGraph` bien formado."""


class WireLimit(BadOutput):
    """Lo leído pasa de lo que el padre admite; el texto es para el usuario."""


def _dump(obj: dict[str, Any]) -> str:
    return json.dumps(obj, ensure_ascii=False, default=str, separators=(",", ":"))


def _evidence_line_chars() -> int:
    return 4 * (MAX_EVIDENCE_BYTES // 3 + 1) + 200


def read_lines(f: Any) -> Iterator[str]:
    """Las líneas de `f` sin leer nunca más de lo que cabe en una: una línea que no es evidencia
    se corta en `MAX_LINE_CHARS + 1` caracteres (y `decode` la rechaza)."""
    while True:
        line = f.readline(MAX_LINE_CHARS + 1)
        if not line:
            return
        if len(line) > MAX_LINE_CHARS and not line.endswith("\n") and line.startswith(_EVIDENCE):
            line += f.readline(_evidence_line_chars() - len(line) + 1)
        yield line


def encode(graph: ParsedGraph) -> Iterator[str]:
    """Una línea por elemento, sin el salto de línea."""
    for e in graph.entities:
        yield _dump({"k": "e", **asdict(e)})
    for lk in graph.links:
        yield _dump({"k": "l", **asdict(lk)})
    for w in graph.warnings:
        yield _dump({"k": "w", "v": w})
    for s in graph.skipped:
        yield _dump({"k": "s", "row": s.row, "reason": s.reason})
    for t in graph.types_schema:
        yield _dump({"k": "t", "v": t})
    for sha, body in graph.evidences.items():
        yield _dump({"k": "v", "sha": sha, "b64": base64.b64encode(body).decode("ascii")})


def error_line(kind: str, **detail: str) -> str:
    return _dump({"k": "x", "kind": kind, **detail})[:MAX_ERROR_LINE]


_STR = {"ref", "type_id", "value", "note", "source", "target", "label", "direction", "style"}
_FIELDS = {
    "e": {f.name for f in fields(ParsedEntity)},
    "l": {f.name for f in fields(ParsedLink)},
}


def _make(cls: Any, kind: str, raw: dict[str, Any]) -> Any:
    raw.pop("k")
    if not set(raw) <= _FIELDS[kind]:
        raise BadOutput(f"campos de más en {kind}")
    for name in _STR & set(raw):
        if not isinstance(raw[name], str):
            raise BadOutput(f"{kind}.{name} no es texto")
    for name in ("properties",):
        if not isinstance(raw.get(name, {}), dict):
            raise BadOutput(f"{kind}.{name} no es un objeto")
    if not isinstance(raw.get("provenance", []), list):
        raise BadOutput(f"{kind}.provenance no es una lista")
    try:
        return cls(**raw)
    except TypeError:
        raise BadOutput(f"{kind} incompleta") from None


def _nodes(value: Any, limit: int) -> int:
    """Elementos de `value` (él incluido), sin recursión; deja de contar al pasar de `limit`."""
    n, stack = 0, [value]
    while stack and n <= limit:
        v = stack.pop()
        n += 1
        if isinstance(v, dict):
            stack.extend(v.values())
        elif isinstance(v, list):
            stack.extend(v)
    return n


class _Budget:
    def __init__(self) -> None:
        self.chars = self.evidence = self.nodes = 0
        self.shared: dict[str, str] = {}

    def line(self, line: str, evidence: bool) -> None:
        if len(line) > (_evidence_line_chars() if evidence else MAX_LINE_CHARS):
            raise WireLimit("Un elemento del fichero ocupa demasiado")
        if not evidence:
            self.chars += len(line)
            if self.chars > MAX_ITEMS_CHARS:
                raise WireLimit("Lo leído del fichero ocupa demasiado")

    def spend(self, n: int) -> None:
        self.nodes += n
        if self.nodes > MAX_NODES:
            raise WireLimit(
                f"El fichero da más de {MAX_NODES} propiedades y elementos: divídelo en varias"
            )

    def share(self, text: str) -> str:
        if len(self.shared) >= _INTERN_MAX:
            return self.shared.get(text, text)
        return self.shared.setdefault(text, text)

    def item(self, item: Any) -> Any:
        props: dict[str, Any] = item.properties
        self.spend(1 + _nodes(props, MAX_NODES) + _nodes(item.provenance, MAX_NODES))
        item.properties = {
            self.share(k): self.share(v) if isinstance(v, str) and len(v) <= 4 else v
            for k, v in props.items()
        }
        return item


def _cap(have: int, limit: int, what: str) -> None:
    if have >= limit:
        raise WireLimit(f"El fichero da más de {limit} {what}: divídelo en varias importaciones")


def decode(lines: Iterable[str]) -> ParsedGraph:
    out = ParsedGraph()
    budget = _Budget()
    for line in lines:
        if not line.strip():
            continue
        evidence = line.startswith(_EVIDENCE)
        budget.line(line, evidence)
        try:
            raw = json.loads(line)
        except ValueError:
            raise BadOutput("línea que no es JSON") from None
        if not isinstance(raw, dict):
            raise BadOutput("línea que no es un objeto")
        k = raw.get("k")
        if evidence and k != "v":  # `{"k":"v","k":"e",...}`: una línea larga que no es evidencia
            raise BadOutput("línea que se hace pasar por evidencia")
        if k == "e":
            _cap(len(out.entities), formats.MAX_PARSED_ENTITIES, "entidades")
            out.entities.append(budget.item(_make(ParsedEntity, "e", raw)))
        elif k == "l":
            _cap(len(out.links), formats.MAX_PARSED_LINKS, "enlaces")
            out.links.append(budget.item(_make(ParsedLink, "l", raw)))
        elif k == "w" and isinstance(raw.get("v"), str):
            budget.spend(1)
            out.warnings.append(raw["v"])
        elif k == "s" and isinstance(raw.get("reason"), str) and isinstance(raw.get("row"), int):
            budget.spend(1)
            out.skipped.append(Skipped(row=raw["row"], reason=raw["reason"]))
        elif k == "t" and isinstance(raw.get("v"), dict):
            if len(out.types_schema) >= MAX_TYPES:
                raise WireLimit(f"El fichero trae más de {MAX_TYPES} tipos")
            budget.spend(_nodes(raw["v"], MAX_NODES))
            out.types_schema.append(raw["v"])
        elif k == "v" and isinstance(raw.get("sha"), str) and isinstance(raw.get("b64"), str):
            budget.evidence += len(raw["b64"]) // 4 * 3
            if budget.evidence > MAX_EVIDENCE_BYTES + 2:
                raise WireLimit("Las evidencias del fichero ocupan demasiado")
            try:
                out.evidences[raw["sha"]] = base64.b64decode(raw["b64"], validate=True)
            except (binascii.Error, ValueError):
                raise BadOutput("evidencia que no es base64") from None
        else:
            raise BadOutput(f"línea desconocida ({str(k)[:20]})")
    return out
