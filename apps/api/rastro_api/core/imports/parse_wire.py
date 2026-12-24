"""Lo que lee un importador, de un proceso a otro: `ParsedGraph` en JSON Lines (F8 · D4).

Nunca pickle: el hijo analiza un fichero hostil y lo que escribe no se ejecuta al leerlo. Cada
línea es un objeto con `k` (qué es) y sus campos:

- `e` entidad, `l` enlace, `w` aviso, `s` fila saltada, `t` tipo que trae el fichero,
- `v` evidencia (`sha` y `b64`, el cuerpo en base64),
- `x` error del análisis (`kind`: `format` con `code` y `message`, `crash` con `type`, `memory`).

El padre lo lee con `decode`, que solo admite los campos de cada clase y sus tipos básicos: una
línea que no encaja es `BadOutput`. Los valores que JSON no representa se pasan como texto.
"""

import base64
import binascii
import json
from collections.abc import Iterable, Iterator
from dataclasses import asdict, fields
from typing import Any

from rastro_sdk.formats import ParsedEntity, ParsedGraph, ParsedLink, Skipped

MAX_ERROR_LINE = 4096  # lo que se lee de una línea de error


class BadOutput(Exception):
    """La salida del hijo no es un `ParsedGraph` bien formado."""


def _dump(obj: dict[str, Any]) -> str:
    return json.dumps(obj, ensure_ascii=False, default=str)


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


def decode(lines: Iterable[str]) -> ParsedGraph:
    out = ParsedGraph()
    for line in lines:
        if not line.strip():
            continue
        try:
            raw = json.loads(line)
        except ValueError:
            raise BadOutput("línea que no es JSON") from None
        if not isinstance(raw, dict):
            raise BadOutput("línea que no es un objeto")
        k = raw.get("k")
        if k == "e":
            out.entities.append(_make(ParsedEntity, "e", raw))
        elif k == "l":
            out.links.append(_make(ParsedLink, "l", raw))
        elif k == "w" and isinstance(raw.get("v"), str):
            out.warnings.append(raw["v"])
        elif k == "s" and isinstance(raw.get("reason"), str) and isinstance(raw.get("row"), int):
            out.skipped.append(Skipped(row=raw["row"], reason=raw["reason"]))
        elif k == "t" and isinstance(raw.get("v"), dict):
            out.types_schema.append(raw["v"])
        elif k == "v" and isinstance(raw.get("sha"), str) and isinstance(raw.get("b64"), str):
            try:
                out.evidences[raw["sha"]] = base64.b64decode(raw["b64"], validate=True)
            except (binascii.Error, ValueError):
                raise BadOutput("evidencia que no es base64") from None
        else:
            raise BadOutput(f"línea desconocida ({str(k)[:20]})")
    return out
