"""Límites de anidamiento de JSON, sin recursión.

El decodificador de Python es recursivo: un cuerpo como `[[[[…` con 100.000 niveles agota la pila
(`RecursionError`) y acabaría en un 500. `DepthScanner` cuenta los `[` y `{` que no están dentro de
una cadena mientras llegan los trozos del cuerpo, antes de decodificarlo, y se detiene en cuanto se
pasa del límite. No valida el JSON: de eso se encarga después el decodificador.
"""

import re
from array import array
from itertools import accumulate
from typing import Any

MAX_BODY_DEPTH = 32
MAX_VALUE_DEPTH = 8

TOO_DEEP_DETAIL: list[dict[str, Any]] = [
    {
        "loc": ["body"],
        "msg": f"El JSON tiene más de {MAX_BODY_DEPTH} niveles de anidamiento",
        "type": "json_too_deep",
    }
]

# Cuantificadores posesivos: sin vuelta atrás, siempre en tiempo lineal (también ante una cadena
# sin cerrar llena de `\\"`). `_COMPLETE`: tramo sin cadenas abiertas; `_STRING`: una cadena
# completa (se quitan antes de contar); `_INSIDE`: el resto de una cadena abierta.
_STRING_BODY = rb'[^"\\]*+(?:\\.[^"\\]*+)*+'
_COMPLETE = re.compile(rb'(?:[^"]++|"' + _STRING_BODY + rb'")*+', re.DOTALL)
_STRING = re.compile(rb'"' + _STRING_BODY + rb'"', re.DOTALL)
_INSIDE = re.compile(_STRING_BODY, re.DOTALL)
_QUOTE, _BACKSLASH = ord('"'), ord("\\")
# Cada `[`/`{` suma 1 y cada `]`/`}` resta 1 (0xFF es -1 en un array de bytes con signo).
_NOT_STRUCTURE = bytes(b for b in range(256) if b not in b"[]{}")
_STEP = bytes.maketrans(b"[{]}", b"\x01\x01\xff\xff")


class TooDeep(Exception):
    """El JSON tiene más niveles de anidamiento que los permitidos."""


class DepthScanner:
    """Cuenta la profundidad de anidamiento de un JSON que llega por trozos.

    Todo el trabajo por byte se hace en C (`re`, `bytes.translate`, `itertools.accumulate`):
    un cuerpo de 5 MiB se revisa en pocos milisegundos.
    """

    def __init__(self, limit: int = MAX_BODY_DEPTH) -> None:
        self.limit = limit
        self.depth = 0
        self.in_string = False
        self.escaped = False  # el trozo anterior acabó en `\\` dentro de una cadena

    def feed(self, chunk: bytes) -> None:
        """Lanza `TooDeep` en cuanto la profundidad pasa del límite."""
        pos = self._skip_string(chunk, 0) if self.in_string else 0
        if self.in_string:
            return
        stop = _COMPLETE.match(chunk, pos).end()  # type: ignore[union-attr]
        self._count(_STRING.sub(b"", chunk[pos:stop]))
        if stop < len(chunk):  # una cadena que sigue en el siguiente trozo
            self.in_string = True
            self._skip_string(chunk, stop + 1)

    def _count(self, structure: bytes) -> None:
        steps = array("b", structure.translate(_STEP, _NOT_STRUCTURE))
        if not steps:
            return
        if max(accumulate(steps, initial=self.depth)) > self.limit:
            raise TooDeep
        # Bajar de 0 es un JSON roto: el decodificador lo rechazará en ese punto.
        self.depth = max(self.depth + sum(steps), 0)

    def _skip_string(self, chunk: bytes, pos: int) -> int:
        """Avanza dentro de una cadena abierta; devuelve dónde acaba (o el final del trozo)."""
        end = len(chunk)
        if self.escaped:
            self.escaped = False
            pos += 1  # el carácter escapado, sea cual sea
        if pos >= end:
            return end
        pos = _INSIDE.match(chunk, pos).end()  # type: ignore[union-attr]
        if pos >= end:
            return end
        if chunk[pos] == _QUOTE:
            self.in_string = False
            return pos + 1
        # Un `\\` al final del trozo: el carácter escapado llega en el siguiente.
        self.escaped = True
        return end


def value_depth(value: Any) -> int:
    """Niveles de anidamiento de un valor ya decodificado (0 para un escalar), sin recursión."""
    deepest = 0
    stack: list[tuple[Any, int]] = [(value, 0)]
    while stack:
        item, depth = stack.pop()
        if isinstance(item, dict):
            children: Any = item.values()
        elif isinstance(item, list):
            children = item
        else:
            continue
        depth += 1
        deepest = max(deepest, depth)
        stack.extend((child, depth) for child in children)
    return deepest
