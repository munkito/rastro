"""Datos que no son de fiar (F7-PLAN §1.5; docs/api/F7-mcp.md §2).

Valores, propiedades, notas, etiquetas y procedencia de las entidades vienen de fuentes externas
o de otras personas: pueden llevar instrucciones para el modelo (prompt injection). Antes de
salir por el MCP se les quitan los caracteres de control (salvo `\\n` y `\\t`) y los de control de
dirección del texto, y cada texto se corta a 2.000 caracteres con el sufijo `…[cortado]`. Las
herramientas los devuelven dentro de un objeto `untrusted`.
"""

import re
from typing import Any

from rastro_api.core.agents.limits import TEXT_MAX_CHARS

CUT_SUFFIX = "…[cortado]"
# C0 (menos \t y \n), DEL, C1 y los controles bidireccionales (U+202A a 202E, U+2066 a 2069)
_CONTROL = re.compile("[\\x00-\\x08\\x0b-\\x1f\\x7f-\\x9f\\u202a-\\u202e\\u2066-\\u2069]")
# tope total de texto de un valor anidado (p. ej. las propiedades de una entidad)
VALUE_BUDGET = 60_000
MAX_ITEMS = 100  # claves de un objeto o elementos de una lista
MAX_DEPTH = 4


def clean_text(text: str, limit: int = TEXT_MAX_CHARS) -> str:
    """Sin caracteres de control y como mucho `limit` caracteres (más el sufijo)."""
    text = _CONTROL.sub("", text)
    return text if len(text) <= limit else text[:limit] + CUT_SUFFIX


def clean_value(value: Any) -> Any:
    """Limpia un valor JSON anidado: textos (también las claves) limpios y cortados, como mucho
    100 elementos por nivel, 4 niveles y 60.000 caracteres en total; lo que sobra se corta."""
    budget = [VALUE_BUDGET]
    return _walk(value, budget, 0)


def _text(text: str, budget: list[int]) -> str:
    out = clean_text(text, max(0, min(TEXT_MAX_CHARS, budget[0])))
    budget[0] -= len(out)
    return out


def _walk(value: Any, budget: list[int], depth: int) -> Any:
    if value is None or isinstance(value, bool | int | float):
        return value
    if isinstance(value, str):
        return _text(value, budget)
    if depth >= MAX_DEPTH or budget[0] <= 0:
        return CUT_SUFFIX
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for i, (k, v) in enumerate(value.items()):
            if i >= MAX_ITEMS or budget[0] <= 0:
                out[CUT_SUFFIX] = True
                break
            out[_text(str(k), budget)] = _walk(v, budget, depth + 1)
        return out
    if isinstance(value, list | tuple):
        items = [_walk(v, budget, depth + 1) for v in list(value)[:MAX_ITEMS]]
        if len(value) > MAX_ITEMS:
            items.append(CUT_SUFFIX)
        return items
    return _text(str(value), budget)
